import argparse
import copy
import json
import logging
import selectors
import socket
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("GameServer")

# ============================================================================
# FSM State Definitions & Message Types (Sprint 1 Specification)
# ============================================================================
STATE_WAITING_FOR_PLAYERS = "WaitingForPlayers"
STATE_GAME_ACTIVE = "GameActive"
STATE_PLAYER_X_TURN = "PlayerXTurn"
STATE_PLAYER_O_TURN = "PlayerOTurn"
STATE_INVALID_MOVE = "InvalidMove"
STATE_PAUSED_RECONNECT = "PausedAwaitingReconnect"
STATE_X_WINS = "XWins"
STATE_O_WINS = "OWins"
STATE_DRAW = "Draw"
STATE_TERMINATED = "Terminated"

MSG_CONNECT = "CONNECT"
MSG_LOBBY_WAIT = "LOBBY_WAIT"
MSG_GAME_START = "GAME_START"
MSG_MOVE = "MOVE"
MSG_STATE_UPDATE = "STATE_UPDATE"
MSG_GAME_OVER = "GAME_OVER"
MSG_DISCONNECT = "DISCONNECT"
MSG_PLAYER_DISCONNECTED = "PLAYER_DISCONNECTED"
MSG_PLAYER_RECONNECTED = "PLAYER_RECONNECTED"
MSG_ERROR = "ERROR"

ERR_OUT_OF_TURN = "OUT_OF_TURN"
ERR_INVALID_CELL = "INVALID_CELL"
ERR_MALFORMED = "MALFORMED_PACKET"
ERR_GAME_NOT_ACTIVE = "GAME_NOT_ACTIVE"
ERR_OPPONENT_DISCONNECTED = "OPPONENT_DISCONNECTED"


# ============================================================================
# Client Session Container
# ============================================================================
class ClientSession:
    """Encapsulates a connected (or temporarily disconnected) client session."""

    def __init__(self, sock: Optional[socket.socket], addr: Tuple[str, int], player_id: str):
        self.sock = sock
        self.addr = addr
        self.player_id = player_id          # e.g., "Player_1", "Player_2", or "PENDING"
        self.player_name = player_id        # Display name from CONNECT
        self.role: Optional[str] = None     # "X" or "O"
        self.recv_buffer = ""               # Accumulator for newline-delimited framing
        self.connected = sock is not None   # Tracks live socket attachment


# ============================================================================
# Authoritative Game State Engine (FSM & Concurrency Discipline)
# ============================================================================
class TicTacToeEngine:
    """Thread-safe authoritative game state engine enforcing the game FSM."""

    def __init__(self):
        # Mutual exclusion lock protecting shared game state
        self.state_lock = threading.Lock()
        self.reset_game()

    def reset_game(self) -> None:
        """Reset board and state machine back to initial state."""
        with self.state_lock:
            self.state = STATE_WAITING_FOR_PLAYERS
            self.board: List[List[str]] = [
                ["-", "-", "-"],
                ["-", "-", "-"],
                ["-", "-", "-"]
            ]
            self.current_turn = "Player_1"  # Player_1 moves first (X)
            self.current_role = "X"
            self.scores: Dict[str, int] = {"Player_1": 0, "Player_2": 0}
            self.seq = 0                    # Monotonic state update sequence counter
            self.player_roles: Dict[str, str] = {}  # {player_id: "X"/"O"}
            self.paused = False
            self.saved_turn_state: Optional[str] = None
            self.disconnected_players: set = set()

    def initialize_game(self, player1_id: str, player2_id: str) -> Dict[str, Any]:
        """Transitions FSM from WaitingForPlayers to GameActive -> PlayerXTurn."""
        with self.state_lock:
            self.state = STATE_GAME_ACTIVE
            self.board = [
                ["-", "-", "-"],
                ["-", "-", "-"],
                ["-", "-", "-"]
            ]
            self.current_turn = player1_id
            self.current_role = "X"
            self.player_roles = {
                player1_id: "X",
                player2_id: "O"
            }
            if player1_id not in self.scores:
                self.scores[player1_id] = 0
            if player2_id not in self.scores:
                self.scores[player2_id] = 0

            # Transition to PlayerXTurn
            self.state = STATE_PLAYER_X_TURN
            self.seq += 1

            snapshot = {
                "state": self.state,
                "board": copy.deepcopy(self.board),
                "active_player": self.current_turn,
                "active_role": self.current_role,
                "scores": copy.deepcopy(self.scores),
                "seq": self.seq,
                "player_roles": copy.deepcopy(self.player_roles)
            }
            logger.info("FSM: WaitingForPlayers -> GameActive -> PlayerXTurn (seq=%d)", self.seq)
            return snapshot

    def check_winner(self) -> Optional[str]:
        """Evaluates 3-in-a-row rows, columns, and diagonals for winner ('X' or 'O')."""
        b = self.board
        # Check rows
        for r in range(3):
            if b[r][0] != "-" and b[r][0] == b[r][1] == b[r][2]:
                return b[r][0]
        # Check columns
        for c in range(3):
            if b[0][c] != "-" and b[0][c] == b[1][c] == b[2][c]:
                return b[0][c]
        # Check diagonals
        if b[0][0] != "-" and b[0][0] == b[1][1] == b[2][2]:
            return b[0][0]
        if b[0][2] != "-" and b[0][2] == b[1][1] == b[2][0]:
            return b[0][2]
        return None

    def is_board_full(self) -> bool:
        return all(self.board[r][c] != "-" for r in range(3) for c in range(3))

    def process_move(self, player_id: str, row: int, col: int) -> Tuple[bool, str, Dict[str, Any]]:
        """Validates and executes a player move according to the FSM.

        All state mutations are executed inside `with self.state_lock:`.
        Returns:
            (success, outcome_type, snapshot_data)
            where outcome_type is one of:
            - "STATE_UPDATE": valid move made, game continues
            - "GAME_OVER": win or draw reached
            - "ERROR": invalid move or out of turn
        """
        with self.state_lock:
            # 1. Check if game is paused awaiting player reconnection
            if self.state == STATE_PAUSED_RECONNECT or self.paused:
                return False, "ERROR", {
                    "error_code": ERR_OPPONENT_DISCONNECTED,
                    "error_message": "Game is paused while waiting for disconnected opponent to reconnect."
                }

            # 2. Validate game is currently active
            if self.state not in (STATE_PLAYER_X_TURN, STATE_PLAYER_O_TURN):
                return False, "ERROR", {
                    "error_code": ERR_GAME_NOT_ACTIVE,
                    "error_message": f"Game is not in active play state (Current state: {self.state})."
                }

            # 2. Validate turn entitlement (Authoritative Out-of-turn rejection)
            if player_id != self.current_turn:
                prev_state = self.state
                self.state = STATE_INVALID_MOVE
                logger.warning("FSM: %s -> InvalidMove (Attempt by %s during %s's turn)",
                               prev_state, player_id, self.current_turn)
                # Revert FSM back to active turn without state mutation
                self.state = prev_state
                return False, "ERROR", {
                    "error_code": ERR_OUT_OF_TURN,
                    "error_message": f"It is not your turn. Current turn: {self.current_turn}."
                }

            # 3. Validate coordinates and board boundaries
            if not (0 <= row <= 2 and 0 <= col <= 2):
                prev_state = self.state
                self.state = STATE_INVALID_MOVE
                self.state = prev_state
                return False, "ERROR", {
                    "error_code": ERR_INVALID_CELL,
                    "error_message": f"Cell ({row}, {col}) is out of bounds [0-2]."
                }

            # 4. Validate cell emptiness
            if self.board[row][col] != "-":
                prev_state = self.state
                self.state = STATE_INVALID_MOVE
                logger.warning("FSM: %s -> InvalidMove (Cell [%d, %d] already occupied)",
                               prev_state, row, col)
                self.state = prev_state
                return False, "ERROR", {
                    "error_code": ERR_INVALID_CELL,
                    "error_message": f"Cell ({row}, {col}) is already occupied by '{self.board[row][col]}'."
                }

            # 5. Commit move mutation
            symbol = self.player_roles.get(player_id, "X")
            self.board[row][col] = symbol
            self.seq += 1

            # 6. Evaluate victory or draw conditions
            winner_symbol = self.check_winner()
            if winner_symbol:
                if winner_symbol == "X":
                    self.state = STATE_X_WINS
                else:
                    self.state = STATE_O_WINS

                self.scores[player_id] = self.scores.get(player_id, 0) + 1
                logger.info("FSM: Move committed -> %s (%s wins!)", self.state, player_id)

                snapshot = {
                    "result": f"{player_id}_Wins",
                    "winner": player_id,
                    "winner_symbol": winner_symbol,
                    "final_board": copy.deepcopy(self.board),
                    "scores": copy.deepcopy(self.scores),
                    "seq": self.seq
                }
                # Transition to Terminated
                self.state = STATE_TERMINATED
                logger.info("FSM: Game ended -> Terminated")
                return True, "GAME_OVER", snapshot

            if self.is_board_full():
                self.state = STATE_DRAW
                logger.info("FSM: Move committed -> Draw (Board full)")
                snapshot = {
                    "result": "Draw",
                    "winner": "None",
                    "winner_symbol": None,
                    "final_board": copy.deepcopy(self.board),
                    "scores": copy.deepcopy(self.scores),
                    "seq": self.seq
                }
                self.state = STATE_TERMINATED
                logger.info("FSM: Game ended -> Terminated")
                return True, "GAME_OVER", snapshot

            # 7. Toggle turn to next player
            if self.state == STATE_PLAYER_X_TURN:
                self.state = STATE_PLAYER_O_TURN
                self.current_role = "O"
            else:
                self.state = STATE_PLAYER_X_TURN
                self.current_role = "X"

            # Find next player_id
            for pid, r in self.player_roles.items():
                if r == self.current_role:
                    self.current_turn = pid
                    break

            logger.info("FSM: Valid move [%d, %d] by %s. Next: %s (%s), seq=%d",
                        row, col, player_id, self.current_turn, self.current_role, self.seq)

            snapshot = {
                "board": copy.deepcopy(self.board),
                "active_player": self.current_turn,
                "active_role": self.current_role,
                "scores": copy.deepcopy(self.scores),
                "seq": self.seq
            }
            return True, "STATE_UPDATE", snapshot

    def pause_for_disconnect(self, disconnected_player_id: str) -> Optional[Dict[str, Any]]:
        """Preserves active game state in memory when a client drops unexpectedly.

        Transitions FSM to PausedAwaitingReconnect so the player can re-attach
        without losing board, turn, scores, or sequence counter.
        """
        with self.state_lock:
            if self.state in (STATE_PLAYER_X_TURN, STATE_PLAYER_O_TURN, STATE_GAME_ACTIVE):
                self.saved_turn_state = self.state
                self.state = STATE_PAUSED_RECONNECT
                self.paused = True
                self.disconnected_players.add(disconnected_player_id)
                logger.info(
                    "FSM: %s -> %s | State preserved in memory for %s "
                    "(board=%s, active_turn=%s, scores=%s, seq=%d)",
                    self.saved_turn_state, self.state, disconnected_player_id,
                    self.board, self.current_turn, self.scores, self.seq
                )
                return {
                    "disconnected_player": disconnected_player_id,
                    "board": copy.deepcopy(self.board),
                    "active_player": self.current_turn,
                    "active_role": self.current_role,
                    "scores": copy.deepcopy(self.scores),
                    "seq": self.seq,
                    "paused_state": self.saved_turn_state
                }
            elif self.state == STATE_PAUSED_RECONNECT:
                self.disconnected_players.add(disconnected_player_id)
                logger.info("FSM: Additional player %s disconnected while paused.", disconnected_player_id)
                return None
            return None

    def resume_after_reconnect(self, reconnected_player_id: str) -> Dict[str, Any]:
        """Restores FSM turn state when a disconnected client re-attaches."""
        with self.state_lock:
            self.disconnected_players.discard(reconnected_player_id)
            if not self.disconnected_players and self.state == STATE_PAUSED_RECONNECT:
                restored_state = self.saved_turn_state or (
                    STATE_PLAYER_X_TURN if self.current_role == "X" else STATE_PLAYER_O_TURN
                )
                self.state = restored_state
                self.paused = False
                self.saved_turn_state = None
            self.seq += 1
            snapshot = {
                "state": self.state,
                "reconnected_player": reconnected_player_id,
                "board": copy.deepcopy(self.board),
                "active_player": self.current_turn,
                "active_role": self.current_role,
                "scores": copy.deepcopy(self.scores),
                "seq": self.seq,
                "player_roles": copy.deepcopy(self.player_roles)
            }
            logger.info(
                "FSM: PausedAwaitingReconnect -> %s | Resumed session for %s "
                "(active_turn=%s, seq=%d)",
                self.state, reconnected_player_id, self.current_turn, self.seq
            )
            return snapshot

    def handle_disconnect_forfeit(self, disconnected_player_id: str) -> Optional[Dict[str, Any]]:
        """Handles intentional application-level DISCONNECT during game play.

        Awards forfeit victory to the remaining player and transitions to Terminated.
        """
        with self.state_lock:
            if self.state in (
                STATE_PLAYER_X_TURN,
                STATE_PLAYER_O_TURN,
                STATE_GAME_ACTIVE,
                STATE_PAUSED_RECONNECT,
            ):
                remaining_player = None
                for pid in self.player_roles:
                    if pid != disconnected_player_id:
                        remaining_player = pid
                        break

                if remaining_player:
                    self.scores[remaining_player] = self.scores.get(remaining_player, 0) + 1
                    symbol = self.player_roles.get(remaining_player, "X")
                    self.state = STATE_X_WINS if symbol == "X" else STATE_O_WINS
                    self.paused = False
                    self.saved_turn_state = None
                    self.disconnected_players.clear()
                    logger.info("FSM: Disconnect forfeit by %s -> %s wins",
                                disconnected_player_id, remaining_player)

                    snapshot = {
                        "result": f"{remaining_player}_Wins",
                        "winner": remaining_player,
                        "winner_symbol": symbol,
                        "final_board": copy.deepcopy(self.board),
                        "scores": copy.deepcopy(self.scores),
                        "seq": self.seq + 1,
                        "reason": f"Opponent {disconnected_player_id} forfeited."
                    }
                    self.state = STATE_TERMINATED
                    return snapshot

            self.state = STATE_TERMINATED
            self.paused = False
            self.saved_turn_state = None
            self.disconnected_players.clear()
            return None


# ============================================================================
# Non-blocking Multiplexed Server Application (Sprint 2 Architecture)
# ============================================================================
class GameServer:
    """Manages network socket multiplexing and client lifecycle."""

    def __init__(self, host: str, port: int):
        self.host = host
        self.port = port
        self.selector = selectors.DefaultSelector()
        self.engine = TicTacToeEngine()
        self.sessions: Dict[socket.socket, ClientSession] = {}
        self.clients_in_order: List[ClientSession] = []

    def start(self) -> None:
        """Initializes TCP listening socket and enters event-driven polling loop."""
        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Avoid TIME_WAIT address conflicts
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind((self.host, self.port))
        server_sock.listen()
        server_sock.setblocking(False)

        # Register listening socket for accept events
        self.selector.register(server_sock, selectors.EVENT_READ, data=None)
        logger.info("Tic-Tac-Toe Server started. Listening on %s:%d (non-blocking I/O multiplexing)",
                    self.host, self.port)

        try:
            while True:
                # Poll registered sockets
                events = self.selector.select(timeout=1.0)
                for key, mask in events:
                    if key.data is None:
                        # New connection on listening socket
                        self._accept_connection(key.fileobj)
                    else:
                        # Data available on client socket
                        self._service_connection(key, mask)
        except KeyboardInterrupt:
            logger.info("Server shutting down by KeyboardInterrupt...")
        finally:
            self._cleanup_all()

    def _accept_connection(self, server_sock: socket.socket) -> None:
        """Accepts an incoming TCP connection from a client."""
        client_sock, addr = server_sock.accept()
        client_sock.setblocking(False)

        disconnected_slots = [s for s in self.clients_in_order if not s.connected]
        if len(self.clients_in_order) >= 2 and not disconnected_slots:
            logger.warning("Room full. Rejecting connection from %s", addr)
            err_msg = {
                "msg_type": MSG_ERROR,
                "player_id": "SERVER",
                "payload": {
                    "error_code": "ROOM_FULL",
                    "error_message": "Game room already has 2 players."
                },
                "timestamp": int(time.time())
            }
            self._send_raw(client_sock, err_msg)
            client_sock.close()
            return

        # Defer final slot assignment / re-attachment until CONNECT arrives
        session = ClientSession(client_sock, addr, "PENDING")
        self.sessions[client_sock] = session
        self.selector.register(client_sock, selectors.EVENT_READ, data=session)
        logger.info("Accepted TCP connection from %s (awaiting CONNECT handshake)", addr)

    def _service_connection(self, key: selectors.SelectorKey, mask: int) -> None:
        """Reads incoming wire stream, accumulates chunks, and splits on newlines."""
        client_sock = key.fileobj
        session: ClientSession = key.data

        try:
            chunk = client_sock.recv(1024)
        except ConnectionResetError as e:
            logger.warning(
                "Caught ConnectionResetError on %s (%s): %s",
                session.player_id, session.addr, e
            )
            self._handle_client_disconnect(session, is_graceful=False)
            return
        except (BrokenPipeError, ConnectionAbortedError, OSError) as e:
            logger.warning(
                "Caught %s on %s (%s): %s",
                type(e).__name__, session.player_id, session.addr, e
            )
            self._handle_client_disconnect(session, is_graceful=False)
            return

        # Critical POSIX rule: 0 bytes indicates EOF from remote socket closure
        if not chunk:
            logger.info(
                "Received 0-byte EOF from %s (%s). Remote closed connection.",
                session.player_id, session.addr
            )
            self._handle_client_disconnect(session, is_graceful=False)
            return

        # Append decoded chunk to accumulator
        session.recv_buffer += chunk.decode("utf-8", errors="replace")

        # Split on newline framing
        while True:
            active_session = self.sessions.get(client_sock)
            if active_session is None or "\n" not in active_session.recv_buffer:
                break
            line, active_session.recv_buffer = active_session.recv_buffer.split("\n", 1)
            line = line.strip()
            if not line:
                continue
            self._process_framed_message(active_session, line)

    def _process_framed_message(self, session: ClientSession, raw_line: str) -> None:
        """Parses a complete JSON frame and executes state transitions."""
        try:
            msg = json.loads(raw_line)
        except json.JSONDecodeError as err:
            logger.error("JSON decode error from %s: %s", session.player_id, err)
            err_resp = {
                "msg_type": MSG_ERROR,
                "player_id": "SERVER",
                "payload": {
                    "error_code": ERR_MALFORMED,
                    "error_message": f"Malformed JSON: {err}"
                },
                "timestamp": int(time.time())
            }
            self._send_raw(session.sock, err_resp)
            return

        msg_type = msg.get("msg_type")
        logger.info("Received [%s] from %s", msg_type, session.player_id)

        if msg_type == MSG_CONNECT:
            self._handle_connect(session, msg)
        elif msg_type == MSG_MOVE:
            self._handle_move(session, msg)
        elif msg_type == MSG_DISCONNECT:
            self._handle_disconnect_message(session)
        else:
            logger.warning("Unknown message type '%s' from %s", msg_type, session.player_id)
            err_resp = {
                "msg_type": MSG_ERROR,
                "player_id": "SERVER",
                "payload": {
                    "error_code": "UNKNOWN_MSG_TYPE",
                    "error_message": f"Unknown message type '{msg_type}'."
                },
                "timestamp": int(time.time())
            }
            self._send_raw(session.sock, err_resp)

    def _handle_connect(self, session: ClientSession, msg: Dict[str, Any]) -> None:
        """Processes player CONNECT: handles initial lobby/start or socket re-attachment."""
        player_name = msg.get("player_id", "Player")

        # Ignore duplicate CONNECT on an already active slot
        if session in self.clients_in_order:
            return

        # Check if there is a disconnected player slot with preserved game state
        disconnected_slots = [s for s in self.clients_in_order if not s.connected]
        if disconnected_slots:
            # Prefer exact match on player_name/player_id; otherwise attach first open slot
            target_slot = None
            for slot in disconnected_slots:
                if player_name == slot.player_name or player_name == slot.player_id:
                    target_slot = slot
                    break
            if target_slot is None:
                target_slot = disconnected_slots[0]

            client_sock = session.sock
            target_slot.sock = client_sock
            target_slot.addr = session.addr
            target_slot.connected = True
            target_slot.recv_buffer = session.recv_buffer
            session.recv_buffer = ""
            if player_name and player_name != "Player" and target_slot.player_name == "Player":
                target_slot.player_name = player_name

            self.sessions[client_sock] = target_slot
            self.selector.modify(client_sock, selectors.EVENT_READ, data=target_slot)

            logger.info(
                "Re-attached socket %s to preserved session %s (Role: %s, Name: %s).",
                target_slot.addr, target_slot.player_id, target_slot.role, target_slot.player_name
            )

            # Restore FSM state and capture synchronized snapshot
            snapshot = self.engine.resume_after_reconnect(target_slot.player_id)

            p1 = self.clients_in_order[0]
            p2 = self.clients_in_order[1]

            # 1. Send GAME_START (resumed=True) to the reconnecting client
            resume_start_msg = {
                "msg_type": MSG_GAME_START,
                "player_id": "SERVER",
                "payload": {
                    "resumed": True,
                    "your_player_id": target_slot.player_id,
                    "your_role": target_slot.role,
                    "player_roles": {
                        p1.player_id: p1.role or "X",
                        p2.player_id: p2.role or "O"
                    },
                    "player_names": {
                        p1.player_id: p1.player_name,
                        p2.player_id: p2.player_name
                    },
                    "starting_player": snapshot["active_player"]
                },
                "timestamp": int(time.time())
            }
            self._send_raw(target_slot.sock, resume_start_msg)

            # 2. Notify the waiting opponent that player reconnected
            reconnected_notice = {
                "msg_type": MSG_PLAYER_RECONNECTED,
                "player_id": "SERVER",
                "payload": {
                    "reconnected_player": target_slot.player_id,
                    "reconnected_role": target_slot.role,
                    "message": (
                        f"{target_slot.player_id} ({target_slot.player_name}) "
                        f"reconnected! Socket re-attached; resuming game."
                    )
                },
                "timestamp": int(time.time())
            }
            self._broadcast(reconnected_notice, exclude_sock=target_slot.sock)

            # 3. Broadcast synchronized STATE_UPDATE to all connected clients
            state_msg = {
                "msg_type": MSG_STATE_UPDATE,
                "player_id": "SERVER",
                "payload": {
                    "resumed": True,
                    "board": snapshot["board"],
                    "active_player": snapshot["active_player"],
                    "active_role": snapshot["active_role"],
                    "scores": snapshot["scores"],
                    "seq": snapshot["seq"]
                },
                "timestamp": int(time.time())
            }
            self._broadcast(state_msg)
            return

        # Normal new-player join path
        if len(self.clients_in_order) >= 2:
            logger.warning("Room full on CONNECT. Rejecting %s", session.addr)
            err_msg = {
                "msg_type": MSG_ERROR,
                "player_id": "SERVER",
                "payload": {
                    "error_code": "ROOM_FULL",
                    "error_message": "Game room already has 2 players."
                },
                "timestamp": int(time.time())
            }
            self._send_raw(session.sock, err_msg)
            self._close_socket_only(session)
            return

        assigned_id = f"Player_{len(self.clients_in_order) + 1}"
        session.player_id = assigned_id
        session.player_name = player_name if player_name else assigned_id
        session.connected = True
        self.clients_in_order.append(session)
        logger.info("Assigned %s (%s) to %s", session.player_id, session.player_name, session.addr)

        if len(self.clients_in_order) == 1:
            # First player waiting in lobby
            wait_msg = {
                "msg_type": MSG_LOBBY_WAIT,
                "player_id": "SERVER",
                "payload": {
                    "your_player_id": session.player_id,
                    "waiting_for": "Player_2"
                },
                "timestamp": int(time.time())
            }
            self._send_raw(session.sock, wait_msg)
            logger.info("Sent LOBBY_WAIT to %s", session.player_id)
        elif len(self.clients_in_order) == 2:
            # Both players joined: initialize game session
            p1 = self.clients_in_order[0]
            p2 = self.clients_in_order[1]
            p1.role = "X"
            p2.role = "O"

            # 1. State machine initialization
            snapshot = self.engine.initialize_game(p1.player_id, p2.player_id)

            # 2. Dispatch GAME_START customized with your_player_id to each client
            for session_item in (p1, p2):
                start_msg = {
                    "msg_type": MSG_GAME_START,
                    "player_id": "SERVER",
                    "payload": {
                        "your_player_id": session_item.player_id,
                        "your_role": session_item.role,
                        "player_roles": {
                            p1.player_id: "X",
                            p2.player_id: "O"
                        },
                        "player_names": {
                            p1.player_id: p1.player_name,
                            p2.player_id: p2.player_name
                        },
                        "starting_player": p1.player_id
                    },
                    "timestamp": int(time.time())
                }
                self._send_raw(session_item.sock, start_msg)

            # 3. Dispatch initial STATE_UPDATE
            state_msg = {
                "msg_type": MSG_STATE_UPDATE,
                "player_id": "SERVER",
                "payload": {
                    "board": snapshot["board"],
                    "active_player": snapshot["active_player"],
                    "active_role": snapshot["active_role"],
                    "scores": snapshot["scores"],
                    "seq": snapshot["seq"]
                },
                "timestamp": int(time.time())
            }
            # Note: broadcast occurs OUTSIDE state_lock
            self._broadcast(state_msg)

    def _handle_move(self, session: ClientSession, msg: Dict[str, Any]) -> None:
        """Processes player MOVE intent and applies authoritative validation."""
        payload = msg.get("payload", {})
        row = payload.get("row")
        col = payload.get("col")

        if row is None or col is None or not isinstance(row, int) or not isinstance(col, int):
            err_msg = {
                "msg_type": MSG_ERROR,
                "player_id": "SERVER",
                "payload": {
                    "error_code": ERR_MALFORMED,
                    "error_message": "MOVE payload must include integer 'row' and 'col'."
                },
                "timestamp": int(time.time())
            }
            self._send_raw(session.sock, err_msg)
            return

        # Execute move against authoritative engine under state_lock
        success, outcome, snapshot = self.engine.process_move(session.player_id, row, col)

        # Broadcast or respond OUTSIDE the lock
        if not success:
            err_msg = {
                "msg_type": MSG_ERROR,
                "player_id": "SERVER",
                "payload": snapshot,
                "timestamp": int(time.time())
            }
            self._send_raw(session.sock, err_msg)
            return

        if outcome == "STATE_UPDATE":
            update_msg = {
                "msg_type": MSG_STATE_UPDATE,
                "player_id": "SERVER",
                "payload": {
                    "board": snapshot["board"],
                    "active_player": snapshot["active_player"],
                    "active_role": snapshot["active_role"],
                    "scores": snapshot["scores"],
                    "seq": snapshot["seq"]
                },
                "timestamp": int(time.time())
            }
            self._broadcast(update_msg)
        elif outcome == "GAME_OVER":
            over_msg = {
                "msg_type": MSG_GAME_OVER,
                "player_id": "SERVER",
                "payload": {
                    "result": snapshot["result"],
                    "final_board": snapshot["final_board"],
                    "winner": snapshot["winner"],
                    "winner_symbol": snapshot["winner_symbol"],
                    "scores": snapshot["scores"],
                    "seq": snapshot["seq"]
                },
                "timestamp": int(time.time())
            }
            self._broadcast(over_msg)

    def _close_socket_only(self, session: ClientSession) -> None:
        """Unregisters and closes the underlying TCP socket without altering game state."""
        client_sock = session.sock
        if client_sock is None:
            session.connected = False
            return

        if client_sock in self.sessions:
            del self.sessions[client_sock]

        try:
            self.selector.unregister(client_sock)
        except (KeyError, ValueError):
            pass

        try:
            client_sock.close()
        except OSError:
            pass

        session.sock = None
        session.connected = False
        session.recv_buffer = ""

    def _handle_disconnect_message(self, session: ClientSession) -> None:
        """Handles graceful application-level DISCONNECT message from a client."""
        logger.info("Client %s sent clean DISCONNECT.", session.player_id)
        self._handle_client_disconnect(session, is_graceful=True)

    def _handle_client_disconnect(self, session: ClientSession, is_graceful: bool = False) -> None:
        """Performs socket teardown; preserves state on abrupt drop or forfeits on quit."""
        if not session.connected and session.sock is None:
            return

        self._close_socket_only(session)
        logger.info("Socket closed for %s (graceful=%s).", session.player_id, is_graceful)

        # Client never completed CONNECT handshake
        if session.player_id == "PENDING":
            return

        if is_graceful:
            if session in self.clients_in_order:
                self.clients_in_order.remove(session)

            # Intentional DISCONNECT awards forfeit win to opponent
            snapshot = self.engine.handle_disconnect_forfeit(session.player_id)
            if snapshot:
                over_msg = {
                    "msg_type": MSG_GAME_OVER,
                    "player_id": "SERVER",
                    "payload": {
                        "result": snapshot["result"],
                        "final_board": snapshot["final_board"],
                        "winner": snapshot["winner"],
                        "winner_symbol": snapshot["winner_symbol"],
                        "scores": snapshot["scores"],
                        "seq": snapshot["seq"],
                        "reason": snapshot.get("reason", "Opponent forfeited.")
                    },
                    "timestamp": int(time.time())
                }
                self._broadcast(over_msg)

            if not any(s.connected for s in self.clients_in_order):
                self.clients_in_order.clear()
                logger.info("All clients disconnected. Resetting game room to WaitingForPlayers.")
                self.engine.reset_game()
            return

        # Unexpected disconnect (ConnectionResetError / BrokenPipeError / abrupt EOF):
        # Preserve game state in memory if an active game has another connected player.
        other_connected = any(s.connected for s in self.clients_in_order if s is not session)
        preserved = self.engine.pause_for_disconnect(session.player_id) if other_connected else None

        if preserved:
            notify_msg = {
                "msg_type": MSG_PLAYER_DISCONNECTED,
                "player_id": "SERVER",
                "payload": {
                    "disconnected_player": session.player_id,
                    "disconnected_role": session.role,
                    "message": (
                        f"{session.player_id} ({session.player_name}) disconnected unexpectedly. "
                        f"Game state preserved in memory; waiting for reconnection..."
                    ),
                    "board": preserved["board"],
                    "active_player": preserved["active_player"],
                    "scores": preserved["scores"],
                    "seq": preserved["seq"]
                },
                "timestamp": int(time.time())
            }
            self._broadcast(notify_msg)
            logger.info(
                "Notified remaining client of %s disconnect. Game state preserved in memory.",
                session.player_id
            )
        else:
            # Game was still in lobby, already terminated, or all players left
            if session in self.clients_in_order:
                self.clients_in_order.remove(session)
            if not any(s.connected for s in self.clients_in_order):
                self.clients_in_order.clear()
                logger.info("No connected clients remain. Resetting game room to WaitingForPlayers.")
                self.engine.reset_game()

    def _send_raw(self, sock: Optional[socket.socket], msg_dict: Dict[str, Any]) -> bool:
        """Serializes message to JSON and transmits newline-delimited frame."""
        if sock is None:
            return False
        try:
            data = (json.dumps(msg_dict) + "\n").encode("utf-8")
            sock.sendall(data)
            return True
        except ConnectionResetError as e:
            logger.warning("Caught ConnectionResetError during send: %s", e)
            return False
        except (BrokenPipeError, ConnectionAbortedError, OSError) as e:
            logger.warning("Error transmitting frame to socket (%s): %s", type(e).__name__, e)
            return False

    def _broadcast(self, msg_dict: Dict[str, Any], exclude_sock: Optional[socket.socket] = None) -> None:
        """Broadcasts a framed message to all currently connected clients."""
        failed_sessions: List[ClientSession] = []
        for session in list(self.clients_in_order):
            if session.connected and session.sock is not None and session.sock != exclude_sock:
                if not self._send_raw(session.sock, msg_dict):
                    failed_sessions.append(session)
        for failed in failed_sessions:
            if failed.connected:
                self._handle_client_disconnect(failed, is_graceful=False)

    def _cleanup_all(self) -> None:
        """Closes all open sockets and selectors during shutdown."""
        logger.info("Cleaning up all sockets and selector registrations...")
        for sock in list(self.sessions.keys()):
            try:
                self.selector.unregister(sock)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass
        self.selector.close()
        logger.info("Server shutdown complete.")


# ============================================================================
# CLI Argument Parser (30 Points)
# ============================================================================
def parse_arguments() -> argparse.Namespace:
    """Parses command line arguments according to Section 2.1."""
    parser = argparse.ArgumentParser(
        description="CS 457 Tic-Tac-Toe Game Server (Sprint 3)"
    )
    parser.add_argument(
        "-p", "--port",
        type=int,
        required=True,
        help="Listening port (binds to 0.0.0.0)"
    )
    return parser.parse_args()


def main() -> None:
    args = parse_arguments()

    # Listening port validation
    if not (1 <= args.port <= 65535):
        print(f"[ERROR] Port {args.port} is invalid. Port must be between 1 and 65535.")
        sys.exit(1)

    # Server must bind to 0.0.0.0 according to Section 2.1
    server = GameServer(host="0.0.0.0", port=args.port)
    server.start()


if __name__ == "__main__":
    main()

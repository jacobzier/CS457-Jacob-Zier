# CS 457 Networked Tic-Tac-Toe

## Demo & Network Explanation Video
* [Watch Sprint 5 Demo & Network Architecture Walkthrough (Google Drive)](https://drive.google.com/file/d/1McpanLaNZPNez6LTRW2IIMElO-PYa3qL/view?usp=sharing)
**Author:** Jacob Zier  
**Target Server Domain:** `server.zier.edu`
A fault-tolerant, two-player networked Tic-Tac-Toe game built in Python 3 using raw TCP stream sockets, newline-delimited JSON framing, an authoritative Finite State Machine (FSM), non-blocking server I/O multiplexing (`selectors`), and in-memory state preservation for mid-game disconnect recovery.

---

## Repository Structure

```text
CS457-Jacob-Zier/
├── README.md
├── .gitignore
├── src/
│   ├── server.py                         # Authoritative multiplexed TCP game server
│   └── client.py                         # Multi-threaded CLI game client with DNS resolution
└── Documentation/
    ├── sow_Jacob_Zier.md                 # Statement of Work & project plan
    ├── protocol_blueprint.md             # Sprint 1: TCP/JSON framing, schemas, socket lifecycle
    ├── fsm_specification.md              # Sprint 1: Mermaid Finite State Machine diagram
    ├── concurrency_design.md             # Sprint 2: Concurrency, lock, and sync design
    ├── sequenceDiagram.md                # Sprint 2: Sequence diagram for turn validation & lock release
    ├── ai_prompts.md                     # Documented AI constraints & system prompts
    ├── gameplay_execution_log.md         # Sprint 3: Full 2-client gameplay console log
    ├── reconnection_execution_log.md     # ConnectionResetError recovery & socket re-attachment log
    ├── sprint_4_topology.yaml            # Sprint 4: CML network topology (jz-Client1, jz-Client2, jz-R1, jz-Server)
    ├── sprint_4_dns_lookup.pcap          # Sprint 4: Wireshark DNS capture
    └── sprint_4_network_report.pdf       # Sprint 4: Network infrastructure report
```

---

## Quick Start & Usage

Requires **Python 3.x** (no external packages needed).

### 1. Start the Server
Binds to `0.0.0.0` on the specified listening port:
```bash
python3 src/server.py -p 8080
```
View server CLI options:
```bash
python3 src/server.py -h
```

### 2. Connect Player 1 & Player 2
Run in two separate terminals using `localhost` (for local testing) or `server.zier.edu` (in the CML lab):
```bash
# Terminal 2 (Player 1 - X)
python3 src/client.py -i localhost -p 8080 -u Alice

# Terminal 3 (Player 2 - O)
python3 src/client.py -i localhost -p 8080 -u Bob
```
Client CLI flags:
- `-h`: Show help message
- `-i HOSTNAME`: Server DNS hostname (required; resolved via `socket.gethostbyname()`)
- `-p PORT`: Server port (required)
- `-u USERNAME`: Optional player display name

### 3. Playing & Disconnecting
When it is your turn (`>>> YOUR TURN <<<`), enter moves as:
- **Row and column (`0–2`):** e.g., `0 2` or `1,1`
- **Keypad cell (`1–9`):** e.g., `3` for top-right
- **`quit` / `exit`:** Sends a graceful `DISCONNECT` message (forfeits the current match)
- **`Ctrl+C` or abrupt drop:** Closes the connection without forfeiting so game state is preserved on the server for reconnection

### 4. Verify Graceful DNS Failure Handling
If a hostname cannot be resolved, the client catches `socket.gaierror`, prints Cisco router DNS troubleshooting guidance, and exits cleanly with status code `1`:
```bash
python3 src/client.py -i nonexistent.zier.edu -p 8080
```

---

## Protocol & Resilience Features

- **Transport & Framing:** Raw TCP (`AF_INET`, `SOCK_STREAM`) with newline-delimited (`\n`) JSON envelopes and per-session receive buffers to handle fragmented or back-to-back packets.
- **Message Types:** `CONNECT`, `LOBBY_WAIT`, `GAME_START`, `MOVE`, `STATE_UPDATE`, `GAME_OVER`, `DISCONNECT`, `PLAYER_DISCONNECTED`, `PLAYER_RECONNECTED`, and `ERROR` (`OUT_OF_TURN`, `INVALID_CELL`, `OPPONENT_DISCONNECTED`, `MALFORMED_PACKET`).
- **Authoritative FSM:** Enforces `WaitingForPlayers`, `GameActive`, `PlayerXTurn`, `PlayerOTurn`, `InvalidMove`, `PausedAwaitingReconnect`, `XWins`, `OWins`, `Draw`, and `Terminated`.
- **Sequence Anti-Jitter (`seq`):** Server increments `seq` on every state change; clients discard out-of-order frames where `seq <= last_seq`.
- **Disconnect Recovery:** If a player drops unexpectedly (`ConnectionResetError`, `BrokenPipeError`, or unexpected 0-byte EOF), the server preserves the board, turn, scores, and `seq` in memory, notifies the remaining player, and re-attaches the socket when the disconnected player re-launches (`python3 src/client.py -i <host> -p <port>`).

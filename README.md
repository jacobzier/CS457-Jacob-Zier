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

---

## Architectural Model Selection (Threads vs. Selectors)

- **Server (`src/server.py`) — Non-Blocking I/O Multiplexing (`selectors`):**  
  Uses a single-threaded `selectors.DefaultSelector` loop with non-blocking sockets (`setblocking(False)`).
- **Client (`src/client.py`) — Two-Thread Model (`threading`):**  
  Uses a background daemon thread for non-blocking socket receives and the main thread for blocking `input()`, synchronized with `threading.Event` flags.

| Trade-off | `selectors` (Server) | Thread-per-Client (`threading`) |
| :--- | :--- | :--- |
| **Resource Overhead** | Low; single event loop with lightweight `ClientSession` buffers. | Higher; allocates an OS thread stack per client. |
| **Context Switching** | Minimal; sequential dispatch in user space without OS thread preemption. | Higher OS scheduling overhead and Python GIL contention. |
| **Synchronization & State Isolation** | `TicTacToeEngine` wraps mutations in `with self.state_lock:`, snapshots via `copy.deepcopy`, and releases the lock **before** network broadcasts. | Shared heap across threads increases deadlock and torn-read risks. |
| **Scalability** | Uses `epoll` on Linux for $O(1)$ readiness checks across idle/turn-based connections. | Thread creation and GIL contention degrade as client count grows. |

---

## Library Choices & Rationale

Implemented exclusively with the **Python 3 Standard Library** (zero external dependencies) for offline deployment on CML nodes:

| Library | Role in Project |
| :--- | :--- |
| **`socket`** | TCP stream sockets (`AF_INET`, `SOCK_STREAM`), `0.0.0.0` binding, DNS resolution (`gethostbyname`), `socket.gaierror`, `ConnectionResetError`, and `BrokenPipeError` handling. |
| **`selectors`** | Non-blocking server I/O multiplexing (`DefaultSelector` / `EVENT_READ`). |
| **`threading`** | Server `threading.Lock` (`state_lock`) for atomic FSM updates; client daemon `Thread` and `threading.Event` for turn gating. |
| **`json`** | Serialization and parsing of newline-delimited protocol messages. |
| **`argparse`** | CLI flag parsing (`-h`, `-p`, `-i`, `-u`) and usage help generation. |
| **`sys`** | Clean exit codes (`sys.exit(1)`) on invalid ports, connection failures, or DNS errors. |
| **`copy`** | `deepcopy()` snapshots of the board and scores inside `state_lock` prior to broadcast. |
| **`logging`** | Timestamped server diagnostics for FSM transitions, sequence counters, socket drops, and re-attachments. |
| **`time`** | Epoch timestamps (`int(time.time())`) for protocol message envelopes. |
| **`typing`** | Type annotations (`Dict`, `List`, `Optional`, `Tuple`, `Any`) for readability. |

---

## Project Retrospective

### What Went Right
- **Blueprint-First Design:** Defining JSON schemas, the Mermaid FSM, and lock-release boundaries in Sprint 1–2 kept `server.py` and `client.py` aligned with minimal rework.
- **Stream Framing:** Per-session `recv_buffer` accumulation with `.split("\n", 1)` eliminated TCP packet fragmentation and coalescing bugs.
- **Network Resilience:** Graceful `socket.gaierror` handling prevented DNS tracebacks, and catching `ConnectionResetError` / abrupt EOF enabled in-memory state preservation and seamless socket re-attachment.
- **Authoritative Server + `seq` Filtering:** Server-side turn/cell validation and monotonic sequence numbers kept both clients strictly synchronized.

### What Could Be Improved
- **Buffered Non-Blocking Writes (`EVENT_WRITE`):** Queuing outbound bytes and registering `selectors.EVENT_WRITE` would prevent `BlockingIOError` on congested links.
- **Session Reconnect Tokens:** Issuing a cryptographic token in `GAME_START` would harden slot re-attachment in multi-client environments.
- **Keep-Alive Heartbeats (`PING`/`PONG`):** Periodic heartbeats or `SO_KEEPALIVE` would detect silent cable pulls before the next write attempt.
- **Multi-Room & Rematch Support:** Supporting multiple concurrent game rooms and an in-session rematch command would allow back-to-back games without restarting clients.

# CS 457 - ConnectionResetError & Session Re-attachment Log

This log demonstrates:
1. Two players playing turns 1 & 2.
2. Client 1 suffering an abrupt TCP Reset (`ConnectionResetError`).
3. The server catching `ConnectionResetError`, preserving the game state in memory (`PausedAwaitingReconnect`), and notifying Client 2.
4. Re-launching Client 1 (`python3 src/client.py -i localhost -p 19880`), the server re-attaching the socket to `Player_1`, and seamless gameplay resumption through Turn 5 victory without state loss.

---

## 1. Server Console Output

```text
[2026-12-05 19:00:52] [INFO] Tic-Tac-Toe Server started. Listening on 0.0.0.0:19880 (non-blocking I/O multiplexing)
[2026-12-05 19:00:52] [INFO] Accepted TCP connection from ('127.0.0.1', 52344) (awaiting CONNECT handshake)
[2026-12-05 19:00:52] [INFO] Received [CONNECT] from PENDING
[2026-12-05 19:00:52] [INFO] Assigned Player_1 (Alice) to ('127.0.0.1', 52344)
[2026-12-05 19:00:52] [INFO] Sent LOBBY_WAIT to Player_1
[2026-12-05 19:00:53] [INFO] Accepted TCP connection from ('127.0.0.1', 52360) (awaiting CONNECT handshake)
[2026-12-05 19:00:53] [INFO] Received [CONNECT] from PENDING
[2026-12-05 19:00:53] [INFO] Assigned Player_2 (Bob) to ('127.0.0.1', 52360)
[2026-12-05 19:00:53] [INFO] FSM: WaitingForPlayers -> GameActive -> PlayerXTurn (seq=1)
[2026-12-05 19:00:53] [INFO] Received [MOVE] from Player_1
[2026-12-05 19:00:53] [INFO] FSM: Valid move [0, 0] by Player_1. Next: Player_2 (O), seq=2
[2026-12-05 19:00:54] [INFO] Received [MOVE] from Player_2
[2026-12-05 19:00:54] [INFO] FSM: Valid move [0, 1] by Player_2. Next: Player_1 (X), seq=3
[2026-12-05 19:00:54] [WARNING] Caught ConnectionResetError on Player_1 (('127.0.0.1', 52344)): [Errno 104] Connection reset by peer
[2026-12-05 19:00:54] [INFO] Socket closed for Player_1 (graceful=False).
[2026-12-05 19:00:54] [INFO] FSM: PlayerXTurn -> PausedAwaitingReconnect | State preserved in memory for Player_1 (board=[['X', 'O', '-'], ['-', '-', '-'], ['-', '-', '-']], active_turn=Player_1, scores={'Player_1': 0, 'Player_2': 0}, seq=3)
[2026-12-05 19:00:54] [INFO] Notified remaining client of Player_1 disconnect. Game state preserved in memory.
[2026-12-05 19:00:55] [INFO] Accepted TCP connection from ('127.0.0.1', 52408) (awaiting CONNECT handshake)
[2026-12-05 19:00:55] [INFO] Received [CONNECT] from PENDING
[2026-12-05 19:00:55] [INFO] Re-attached socket ('127.0.0.1', 52408) to preserved session Player_1 (Role: X, Name: Alice).
[2026-12-05 19:00:55] [INFO] FSM: PausedAwaitingReconnect -> PlayerXTurn | Resumed session for Player_1 (active_turn=Player_1, seq=4)
[2026-12-05 19:00:56] [INFO] Received [MOVE] from Player_1
[2026-12-05 19:00:56] [INFO] FSM: Valid move [1, 1] by Player_1. Next: Player_2 (O), seq=5
[2026-12-05 19:00:56] [INFO] Received [MOVE] from Player_2
[2026-12-05 19:00:56] [INFO] FSM: Valid move [0, 2] by Player_2. Next: Player_1 (X), seq=6
[2026-12-05 19:00:56] [INFO] Received [MOVE] from Player_1
[2026-12-05 19:00:56] [INFO] FSM: Move committed -> XWins (Player_1 wins!)
[2026-12-05 19:00:56] [INFO] FSM: Game ended -> Terminated
[2026-12-05 19:00:56] [INFO] Received 0-byte EOF from Player_1 (('127.0.0.1', 52408)). Remote closed connection.
[2026-12-05 19:00:56] [INFO] Socket closed for Player_1 (graceful=False).
[2026-12-05 19:00:56] [INFO] Received 0-byte EOF from Player_2 (('127.0.0.1', 52360)). Remote closed connection.
[2026-12-05 19:00:56] [INFO] Socket closed for Player_2 (graceful=False).
[2026-12-05 19:00:56] [INFO] No connected clients remain. Resetting game room to WaitingForPlayers.
```

---

## 2. Client 2 (Player_2 / Bob - Remained Connected) Console Output

```text
[INFO] Resolved 'localhost' -> 127.0.0.1
[INFO] Connecting to game server at 127.0.0.1:19880...
[INFO] Successfully connected to localhost (127.0.0.1:19880)

==================================================
               GAME START!
==================================================
  * Player_1 (Alice): Role X
  * Player_2 (Bob): Role O

Starting Player: Player_1
You are: Player_2 (Mark: 'O')
==================================================

      Current Board:                Cell Key (1-9):
        0   1   2
     0  - | - | -                   1 | 2 | 3
       ---+---+---                 ---+---+---
     1  - | - | -                   4 | 5 | 6
       ---+---+---                 ---+---+---
     2  - | - | -                   7 | 8 | 9

Scores: Player_1: 0 | Player_2: 0  [Frame seq=1]

>>> Waiting for opponent (Player_1 / 'X')... <<<

      Current Board:                Cell Key (1-9):
        0   1   2
     0  X | - | -                   1 | 2 | 3
       ---+---+---                 ---+---+---
     1  - | - | -                   4 | 5 | 6
       ---+---+---                 ---+---+---
     2  - | - | -                   7 | 8 | 9

Scores: Player_1: 0 | Player_2: 0  [Frame seq=2]

>>> YOUR TURN (O) <<<
Enter move for 'O' (row col [0-2], key [1-9], or 'quit'): 
      Current Board:                Cell Key (1-9):
        0   1   2
     0  X | O | -                   1 | 2 | 3
       ---+---+---                 ---+---+---
     1  - | - | -                   4 | 5 | 6
       ---+---+---                 ---+---+---
     2  - | - | -                   7 | 8 | 9

Scores: Player_1: 0 | Player_2: 0  [Frame seq=3]

>>> Waiting for opponent (Player_1 / 'X')... <<<

[CONNECTION NOTICE] Player_1 (Alice) disconnected unexpectedly. Game state preserved in memory; waiting for reconnection...
>>> Game paused. Waiting for opponent to reconnect... <<<

[CONNECTION NOTICE] Player_1 (Alice) reconnected! Socket re-attached; resuming game.

      Current Board:                Cell Key (1-9):
        0   1   2
     0  X | O | -                   1 | 2 | 3
       ---+---+---                 ---+---+---
     1  - | - | -                   4 | 5 | 6
       ---+---+---                 ---+---+---
     2  - | - | -                   7 | 8 | 9

Scores: Player_1: 0 | Player_2: 0  [Frame seq=4]

>>> Waiting for opponent (Player_1 / 'X')... <<<

      Current Board:                Cell Key (1-9):
        0   1   2
     0  X | O | -                   1 | 2 | 3
       ---+---+---                 ---+---+---
     1  - | X | -                   4 | 5 | 6
       ---+---+---                 ---+---+---
     2  - | - | -                   7 | 8 | 9

Scores: Player_1: 0 | Player_2: 0  [Frame seq=5]

>>> YOUR TURN (O) <<<
Enter move for 'O' (row col [0-2], key [1-9], or 'quit'): 
      Current Board:                Cell Key (1-9):
        0   1   2
     0  X | O | O                   1 | 2 | 3
       ---+---+---                 ---+---+---
     1  - | X | -                   4 | 5 | 6
       ---+---+---                 ---+---+---
     2  - | - | -                   7 | 8 | 9

Scores: Player_1: 0 | Player_2: 0  [Frame seq=6]

>>> Waiting for opponent (Player_1 / 'X')... <<<

      Current Board:                Cell Key (1-9):
        0   1   2
     0  X | O | O                   1 | 2 | 3
       ---+---+---                 ---+---+---
     1  - | X | -                   4 | 5 | 6
       ---+---+---                 ---+---+---
     2  - | - | X                   7 | 8 | 9


**************************************************
                  GAME OVER
**************************************************
Result: Player_1_Wins
Winner: Player_1 ('X')
Final Scores: Player_1: 1 | Player_2: 0
**************************************************

[INFO] Client connection closed.
```

---

## 3. Client 1 (Player_1 - Re-launched Session) Console Output

```text
[INFO] Resolved 'localhost' -> 127.0.0.1
[INFO] Connecting to game server at 127.0.0.1:19880...
[INFO] Successfully connected to localhost (127.0.0.1:19880)

==================================================
        GAME RESUMED (SESSION RE-ATTACHED)!
==================================================
  * Player_1 (Alice): Role X
  * Player_2 (Bob): Role O

Resuming Turn: Player_1
You are: Player_1 (Mark: 'X')
==================================================

      Current Board:                Cell Key (1-9):
        0   1   2
     0  X | O | -                   1 | 2 | 3
       ---+---+---                 ---+---+---
     1  - | - | -                   4 | 5 | 6
       ---+---+---                 ---+---+---
     2  - | - | -                   7 | 8 | 9

Scores: Player_1: 0 | Player_2: 0  [Frame seq=4]

>>> YOUR TURN (X) <<<
Enter move for 'X' (row col [0-2], key [1-9], or 'quit'): 
      Current Board:                Cell Key (1-9):
        0   1   2
     0  X | O | -                   1 | 2 | 3
       ---+---+---                 ---+---+---
     1  - | X | -                   4 | 5 | 6
       ---+---+---                 ---+---+---
     2  - | - | -                   7 | 8 | 9

Scores: Player_1: 0 | Player_2: 0  [Frame seq=5]

>>> Waiting for opponent (Player_2 / 'O')... <<<

      Current Board:                Cell Key (1-9):
        0   1   2
     0  X | O | O                   1 | 2 | 3
       ---+---+---                 ---+---+---
     1  - | X | -                   4 | 5 | 6
       ---+---+---                 ---+---+---
     2  - | - | -                   7 | 8 | 9

Scores: Player_1: 0 | Player_2: 0  [Frame seq=6]

>>> YOUR TURN (X) <<<
Enter move for 'X' (row col [0-2], key [1-9], or 'quit'): 
      Current Board:                Cell Key (1-9):
        0   1   2
     0  X | O | O                   1 | 2 | 3
       ---+---+---                 ---+---+---
     1  - | X | -                   4 | 5 | 6
       ---+---+---                 ---+---+---
     2  - | - | X                   7 | 8 | 9


**************************************************
                  GAME OVER
**************************************************
Result: Player_1_Wins
Winner: Player_1 ('X')
Final Scores: Player_1: 1 | Player_2: 0
**************************************************

[INFO] Client connection closed.
```

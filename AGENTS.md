# Project Specification & Agent Rules: Routing Simulator

## 1. Project Context & Environment
- **Course / Layer:** Computer Network — Network Layer (Tầng 3).
- **Topic:** Simulating Distance Vector (Bellman-Ford + Poisoned Reverse) and Link State (Dijkstra) Routing.
- **References:** Kurose & Ross, *Computer Networking: A Top-Down Approach*, 8th ed., Section 5.2 & Programming Assignment: Distance Vector Routing.
- **Environment:** Ubuntu Linux (WSL2), Python 3.8+.
- **Dependencies:**
  - Chỉ sử dụng **Python Standard Library** (`socket`, `json`, `subprocess`, `heapq`, `argparse`, `time`, `pathlib`, `select`) cho toàn bộ mã nguồn trong `src/` và `tests/`.
  - Chỉ cho phép dùng `matplotlib` cho script vẽ biểu đồ phân tích riêng (nếu có).
- **Network Safety:** Mọi lưu lượng mạng **CHỈ** được gửi và nhận nội bộ trên giao diện loopback `127.0.0.1` (cổng UDP `5001`–`5010`). Tuyệt đối không gửi gói tin ra mạng bên ngoài.
- **Paths:** Không dùng đường dẫn tuyệt đối (hardcoded absolute paths). Luôn sử dụng đường dẫn tương đối tính từ thư mục gốc dự án (`routing-simulator/`).

## 2. Project Directory Structure
```text
routing-simulator/
├── AGENTS.md
├── README.md
├── topologies/
│   ├── topo_3nodes.json        # Đồ thị 3 nút X-Y-Z (Count-to-Infinity & Poisoned Reverse)
│   └── topo_6nodes.json        # Đồ thị 6 nút chuẩn (Hình 5.3 Kurose & Ross Ed. 8)
├── src/
│   ├── dijkstra.py             # Thuật toán Link State (Dijkstra)
│   ├── router.py               # Tiến trình Router độc lập (Bellman-Ford, UDP, Poisoned Reverse)
│   ├── simulator.py            # Điều phối đa tiến trình, gửi LINK_UPDATE, cross-check Dijkstra
│   └── utils.py                # Đọc topology JSON, định dạng in bảng định tuyến
├── tests/                      # Script kiểm thử độc lập (VD: test_udp_echo.py)
├── captures/                   # Lưu file bắt gói tin .pcap từ tcpdump
├── logs/                       # Lưu log bảng định tuyến & file kết quả final_dv_<ID>.json
├── report/                     # Báo cáo kỹ thuật (8-12 trang)
└── slides/                     # Slide thuyết trình
```

## 3. Interface Contract (Cả nhóm tuân thủ cố định — KHÔNG tự ý thay đổi)

### 3.1. Topology File Format (`topologies/*.json`)
```json
{
  "infinity": 100,
  "nodes": {
    "X": { "host": "127.0.0.1", "port": 5001 },
    "Y": { "host": "127.0.0.1", "port": 5002 },
    "Z": { "host": "127.0.0.1", "port": 5003 }
  },
  "links": [
    { "u": "X", "v": "Y", "cost": 4 },
    { "u": "Y", "v": "Z", "cost": 1 },
    { "u": "X", "v": "Z", "cost": 50 }
  ]
}
```
- Liên kết là **vô hướng** (hai chiều với cùng trọng số `cost`).

### 3.2. UDP Packet Format (JSON mã hóa UTF-8 qua `SOCK_DGRAM`)
Tất cả bản tin định tuyến và điều khiển gửi qua UDP đều dùng JSON với 3 giá trị `type`:

1. **Trao đổi Distance Vector (`DV_UPDATE`):**
```json
{
  "type": "DV_UPDATE",
  "sender": "Y",
  "round": 1,
  "poisoned_reverse": false,
  "vector": {
    "X": 4,
    "Y": 0,
    "Z": 1
  }
}
```
2. **Thay đổi chi phí liên kết (`LINK_UPDATE`)** — do `simulator.py` gửi tới cả 2 đầu mút của liên kết:
```json
{
  "type": "LINK_UPDATE",
  "neighbor": "X",
  "new_cost": 60
}
```
3. **Dừng tiến trình (`SHUTDOWN`):**
```json
{
  "type": "SHUTDOWN"
}
```

### 3.3. CLI Interfaces
- **Router (`src/router.py`):** Mỗi nút chạy là 1 tiến trình hệ điều hành độc lập:
  ```bash
  python3 src/router.py --id <NODE_ID> --topology <PATH> [--poisoned-reverse] [--interval <SEC>] [--rounds <N>] [--log-dir <DIR>]
  ```
- **Dijkstra (`src/dijkstra.py`):** Chạy được độc lập từ CLI và import được hàm `compute_all_shortest_paths(topology)` từ `simulator.py`:
  ```bash
  python3 src/dijkstra.py --topology <PATH>
  ```
- **Simulator (`src/simulator.py`):**
  ```bash
  python3 src/simulator.py --topology <PATH> [--poisoned-reverse] [--interval <SEC>] [--rounds <N>] [--change-link <U> <V> <NEW_COST> --change-at-round <R>]
  ```

### 3.4. Round Convention, Logging & Final Output
- Chu kỳ mặc định: `interval = 0.5` giây/round (có thể chỉnh thành `1.0` khi live demo).
- Mỗi round tại mỗi router gồm 3 pha: **Send** `DV_UPDATE` -> **Receive** các gói tin trong khung thời gian round -> **Recompute** Bellman-Ford & **Print** bảng định tuyến.
- **Poisoned Reverse rule:** Khi bật `--poisoned-reverse`, nếu `next_hop[dest] == neighbor` (với `dest != neighbor` và `dest != self_id`), router đặt `vector[dest] = infinity` trong bản tin gửi riêng cho `neighbor` đó.
- **Định dạng in bảng định tuyến sau mỗi round:**
  ```text
  === [Node Y] Round 1 ===
  Dest | Cost | Next Hop
  -----+------+---------
  X    | 4    | X
  Y    | 0    | Y
  Z    | 1    | Z
  Status: UPDATED
  ```
  (`Status` là `UPDATED` nếu bảng thay đổi so với round trước, ngược lại là `STABLE`.)
- **Điều kiện hội tụ:** Một nút được coi là ổn định khi bảng định tuyến không đổi trong **3 round liên tiếp**.
- **File kết quả cuối (`logs/final_dv_<NODE_ID>.json`)** để `simulator.py` tự động cross-check với Dijkstra:
  ```json
  {
    "node": "Y",
    "converged_round": 3,
    "table": {
      "X": { "cost": 4, "next_hop": "X" },
      "Y": { "cost": 0, "next_hop": "Y" },
      "Z": { "cost": 1, "next_hop": "Z" }
    }
  }
  ```
- **Quy tắc Cross-check:** Đối chiếu mọi cặp `(source, dest)`: `dv_cost` **bắt buộc** bằng `dijkstra_cost` (nếu có nhiều đường đi hòa chi phí tối ưu, `next_hop` có thể khác nhau).

## 4. Team Ownership & Agent Workflow
- **Sinh viên A:** `src/dijkstra.py`, `src/router.py`.
- **Sinh viên B:** `topologies/*.json`, `src/utils.py`, `src/simulator.py`, `tests/`, script bắt gói tin `.pcap` và script vẽ biểu đồ.
- **Quy tắc cho AI Agent:**
  1. Chỉ tạo hoặc chỉnh sửa các file thuộc phạm vi thành viên đang thao tác yêu cầu. Không tự ý sửa đổi định dạng trong mục 3 (*Interface Contract*) trừ khi người dùng yêu cầu rõ ràng.
  2. Viết chú thích (comment) ngắn gọn bằng tiếng Việt giải thích rõ các đoạn xử lý socket UDP, timeout, đa tiến trình và thuật toán để sinh viên hiểu rõ khi trả lời Q&A.
  3. Không tự ý chạy lệnh `sudo tcpdump` nền trong terminal của Agent (người dùng sẽ tự chạy `tcpdump` ở một cửa sổ terminal riêng).
  4. Sau khi chỉnh sửa code, luôn chạy kiểm thử tương ứng và tóm tắt ngắn gọn các thay đổi.
# Routing Simulator — Distance Vector & Link State

Dự án mô phỏng hai nhóm thuật toán định tuyến nền tảng của tầng Mạng (Network Layer — Tầng 3): **Distance Vector (Bellman-Ford phân tán + Poisoned Reverse)** và **Link State (Dijkstra)** bằng Python đa tiến trình giao tiếp qua UDP trên giao diện loopback (`127.0.0.1`).

- **Môn học:** Computer Network — Network Layer (Tầng 3)
- **Tài liệu tham khảo:** Kurose & Ross, *Computer Networking: A Top-Down Approach*, 8th ed., Section 5.2 & Programming Assignment: Distance Vector Routing
- **An toàn mạng:** Toàn bộ gói tin UDP chỉ được gửi và nhận nội bộ trên loopback `127.0.0.1` (cổng `5001`–`5010`). Tuyệt đối không phát tán lưu lượng ra mạng bên ngoài.

### Phân công nhóm

| Thành viên | Vai trò | Phạm vi tệp chính |
| :--- | :--- | :--- |
| **Sinh viên A** | Core Algorithm & Backend | `src/dijkstra.py`, `src/router.py`, báo cáo Chương 3 & phần thực nghiệm Chương 4, `README.md`, kịch bản thuyết trình kỹ thuật |
| **Sinh viên B** | Networking & Evaluation | `topologies/*.json`, `src/utils.py`, `src/simulator.py`, `tests/`, bắt gói tin `.pcap` bằng `tcpdump`/Wireshark, biểu đồ `matplotlib`, báo cáo Chương 1–2 & phần phân tích Wireshark Chương 4 |

---

## 1. Yêu cầu môi trường & Cài đặt

- **Hệ điều hành:** Ubuntu Linux (máy vật lý, máy ảo VMware/VirtualBox hoặc WSL2 trên Windows).
- **Python:** `Python 3.8+` (mã nguồn trong `src/` và `tests/` chỉ dùng **Python Standard Library**: `socket`, `json`, `subprocess`, `heapq`, `argparse`, `time`, `pathlib`, `select`, `signal` — không cần `pip install`).
- **Tùy chọn:** `matplotlib` chỉ dùng cho script vẽ biểu đồ phân tích riêng (nếu có).
- **Công cụ bắt & phân tích gói tin:**

```bash
sudo apt update && sudo apt install -y python3 tcpdump tshark
```

Trên Windows (WSL2), cài thêm **Wireshark GUI** từ `wireshark.org` để mở trực tiếp các tệp `.pcap` trong thư mục `captures/`.

### Kiểm tra môi trường

```bash
python3 --version
tcpdump --version
ip a show lo
```

Đảm bảo giao diện `lo` ở trạng thái `UP` với địa chỉ `127.0.0.1/8`.

---

## 2. Cấu trúc thư mục dự án

```text
routing-simulator/
├── AGENTS.md                              # Đặc tả kỹ thuật & Interface Contract cố định
├── README.md                              # Hướng dẫn cài đặt và tái lập thực nghiệm
├── topologies/
│   ├── topo_3nodes.json                   # Đồ thị 3 nút X-Y-Z (Count-to-Infinity & Poisoned Reverse)
│   └── topo_6nodes.json                   # Đồ thị 6 nút chuẩn (Hình 5.3 Kurose & Ross Ed. 8)
├── src/
│   ├── dijkstra.py                        # Link State (Dijkstra dùng heapq) — Sinh viên A
│   ├── router.py                          # Tiến trình Router độc lập (DV + PR + UDP) — Sinh viên A
│   ├── utils.py                           # Đọc topology, định dạng bảng & JSON UDP — Sinh viên B
│   └── simulator.py                       # Điều phối đa tiến trình & cross-check — Sinh viên B (đang tích hợp)
├── tests/
│   └── test_udp_echo.py                   # Kiểm thử gửi/nhận DV_UPDATE UDP 2 tiến trình
├── captures/                              # Lưu các tệp vết gói tin .pcap từ tcpdump
├── logs/                                  # Log từng round (router_<ID>.log) & final_dv_<ID>.json
├── report/                                # Báo cáo kỹ thuật (8–12 trang)
└── slides/                                # Slide thuyết trình
```

---

## 3. Hướng dẫn chạy & Tái lập kết quả

Tất cả lệnh dưới đây được chạy từ **thư mục gốc dự án** (`routing-simulator/`).

### 3.1. Chạy thuật toán Link State (Dijkstra) độc lập

```bash
# In bảng định tuyến tối ưu của toàn bộ 6 nút (topo chuẩn Kurose & Ross)
python3 src/dijkstra.py --topology topologies/topo_6nodes.json

# Chỉ in bảng định tuyến của một nút nguồn cụ thể
python3 src/dijkstra.py --topology topologies/topo_6nodes.json --source U

# Chạy trên topo 3 nút X-Y-Z
python3 src/dijkstra.py --topology topologies/topo_3nodes.json
```

### 3.2. Kiểm thử trao đổi gói UDP giữa 2 tiến trình

```bash
python3 tests/test_udp_echo.py
# Hoặc tùy chỉnh số round và chu kỳ:
python3 tests/test_udp_echo.py --rounds 5 --interval 1.0
```

### 3.3. Chạy các tiến trình Router Distance Vector độc lập

Cú pháp chuẩn theo `AGENTS.md`:

```bash
python3 src/router.py --id <NODE_ID> --topology <PATH> [--poisoned-reverse] [--interval <SEC>] [--rounds <N>] [--log-dir <DIR>]
```

Ví dụ mở 3 cửa sổ terminal riêng biệt cho topo 3 nút (mỗi nút là một PID độc lập):

```bash
# Terminal 1
python3 src/router.py --id X --topology topologies/topo_3nodes.json --interval 1.0 --rounds 15 --log-dir logs
# Terminal 2
python3 src/router.py --id Y --topology topologies/topo_3nodes.json --interval 1.0 --rounds 15 --log-dir logs
# Terminal 3
python3 src/router.py --id Z --topology topologies/topo_3nodes.json --interval 1.0 --rounds 15 --log-dir logs
```

Kiểm chứng các tiến trình router đang chạy song song ở một terminal khác:

```bash
ps aux | grep router.py
```

### 3.4. Chạy điều phối toàn kịch bản qua `src/simulator.py`

Khi `src/simulator.py` (phần Sinh viên B) được tích hợp, sử dụng đúng các cờ CLI sau:

```bash
# Kịch bản 1: Hội tụ bình thường trên topo 6 nút & tự động cross-check Dijkstra
python3 src/simulator.py --topology topologies/topo_6nodes.json --interval 0.5 --rounds 15

# Kịch bản 2: Tái hiện Count-to-Infinity (không bật Poisoned Reverse)
python3 src/simulator.py --topology topologies/topo_3nodes.json --interval 0.5 --rounds 60 \
    --change-link X Y 60 --change-at-round 5

# Kịch bản 3: Khắc phục bằng Poisoned Reverse (đặt --interval 1.0 khi live demo)
python3 src/simulator.py --topology topologies/topo_3nodes.json --poisoned-reverse \
    --interval 0.5 --rounds 15 --change-link X Y 60 --change-at-round 5
```

### 3.5. Bắt gói tin `.pcap` bằng `tcpdump` & Phân tích trên Wireshark

Mở **Terminal 1** để bắt gói tin trên giao diện loopback `lo` (trước khi khởi chạy mô phỏng ở Terminal 2):

```bash
# Kịch bản 1: Topo 6 nút bình thường
sudo tcpdump -i lo udp portrange 5001-5006 -w captures/01_dv_6nodes_normal.pcap

# Kịch bản 2: Count-to-Infinity (không dùng Poisoned Reverse)
sudo tcpdump -i lo udp portrange 5001-5003 -w captures/02_count_to_infinity_no_pr.pcap

# Kịch bản 3: Poisoned Reverse
sudo tcpdump -i lo udp portrange 5001-5003 -w captures/03_poisoned_reverse.pcap
```

Nhấn `Ctrl + C` tại Terminal 1 sau khi mô phỏng hội tụ. Mở tệp `.pcap` bằng Wireshark với bộ lọc hiển thị:

```text
udp.port >= 5001 && udp.port <= 5006
```

- Với `02_count_to_infinity_no_pr.pcap`: quan sát các bản tin `DV_UPDATE` qua lại giữa `Y` và `Z` có chi phí tăng dần `5 → 6 → 7 → ... → 50`.
- Với `03_poisoned_reverse.pcap`: quan sát gói `Z → Y` chứa giá trị `"X": 100` (Infinity).
- Trích xuất thống kê tại `Statistics -> Capture File Properties` và `Statistics -> Conversations -> UDP`.

---

## 4. Tóm tắt kết quả thực nghiệm đã kiểm chứng

Các số liệu dưới đây được ghi nhận trực tiếp từ `src/router.py` và `src/dijkstra.py` (Ubuntu WSL2, Python 3.14.4):

| Kịch bản | Cấu hình | Kết quả hội tụ | Đối chiếu Dijkstra |
| :--- | :--- | :--- | :--- |
| **1. Topo 6 nút bình thường** | `topo_6nodes.json` (`INF=100`) | `converged_round`: `U:5, V:5, W:5, X:4, Y:4, Z:5` | **36/36 cặp (100%)** khớp chi phí & `next_hop` |
| **2. Count-to-Infinity (Không PR)** | `topo_3nodes.json`, `X–Y: 4 → 60` tại Round 4 | `Y → X` đếm `6, 8, ..., 50, 51` (**46** round cập nhật; `converged_round`: `X:7, Y:53, Z:52`) | **9/9 cặp (100%)** khớp chi phí |
| **3. Poisoned Reverse (Có PR)** | `topo_3nodes.json`, `--poisoned-reverse`, `X–Y: 4 → 60` tại Round 4 | `Y → X` nhảy `4 → 60 → 51` (**2** round cập nhật; `converged_round`: `X:7, Y:9, Z:8`; giảm **~89,8%** gói `DV_UPDATE` ước tính) | **9/9 cặp (100%)** khớp chi phí |
| **4. Đứt liên kết (`INF=30`)** | `X–Y=4, Y–Z=1, X–Z=30`, cắt `X–Y → 30` ở Round 3 | Không PR: đếm chạm `30` (`Y:30, Z:31`); Có PR: nhảy thẳng `30 (-)` (`Y:6, Z:7`) | **100%** khớp (`cost=30, next_hop=None`) |
| **5. Vòng lặp 3 nút (Có PR)** | `W–X=1, X–Y=1, Y–Z=1, Z–X=5, INF=20`, cắt `W–X → 20` | `X → W` vẫn lặp `1 → 8 → 15 → 20 (-)` (`W:6, X:12, Y:13, Z:14`) dù bật PR | **100%** khớp; minh chứng giới hạn PR |

---

## 5. Tài liệu liên quan

- [AGENTS.md](AGENTS.md) — Quy ước kiến trúc, định dạng gói tin UDP, CLI và quy tắc làm việc nhóm.
- Bản nháp báo cáo Chương 3 & Chương 4 (phần Sinh viên A): `report/chapter3_system_design.md` và `report/chapter4_experiments_student_a.md` *(trên nhánh `docs/report-day4` / PR #5)*.

---

## 6. Xử lý sự cố thường gặp

- **`[Errno 98] Address already in use`:** Một tiến trình router cũ vẫn đang chiếm cổng UDP `5001`–`5010`. Kiểm tra bằng `ps aux | grep router.py` và dừng bằng `pkill -f src/router.py` trước khi chạy lại.
- **`FileNotFoundError: Không tìm thấy file topology`:** Đảm bảo luôn chạy lệnh từ thư mục gốc `routing-simulator/` (dùng đường dẫn tương đối như `topologies/topo_3nodes.json`).
- **Không thấy gói tin trong Wireshark:** Kiểm tra đã bắt đúng giao diện loopback (`-i lo`) và bộ lọc hiển thị là `udp.port >= 5001 && udp.port <= 5006`.
- **Dọn log cũ giữa các lần chạy:** Chạy `rm -f logs/*.json logs/*.log` để đảm bảo kết quả cross-check chỉ đọc dữ liệu của lần chạy mới nhất.

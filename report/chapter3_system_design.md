# CHƯƠNG 3: THIẾT KẾ VÀ CÀI ĐẶT HỆ THỐNG MÔ PHỎNG

Chương này trình bày kiến trúc phần mềm, đặc tả giao tiếp (Interface Contract), thiết kế tiến trình định tuyến Distance Vector (`src/router.py`) kèm các cơ chế đồng bộ vòng lặp, kỹ thuật Poisoned Reverse và mô-đun đối chiếu Link State (`src/dijkstra.py`). Toàn bộ mã nguồn trong `src/` chỉ sử dụng **Python Standard Library** (`socket`, `json`, `select`, `signal`, `heapq`, `argparse`, `time`, `pathlib`) và hoạt động hoàn toàn trên giao diện loopback `127.0.0.1` (cổng UDP `5001`–`5010`).

---

## 3.1. Kiến trúc tổng thể hệ thống mô phỏng

Thay vì mô phỏng các router bằng hàm hoặc luồng (thread) dùng chung bộ nhớ, hệ thống tuân thủ nguyên tắc *"each node is a process"*: mỗi router được khởi chạy thành **một tiến trình hệ điều hành độc lập** có PID riêng, không gian địa chỉ riêng và một socket UDP lắng nghe trên cổng riêng của địa chỉ `127.0.0.1`. Cách thiết kế này mô phỏng sát bản chất phân tán của các giao thức định tuyến thực tế, đồng thời cho phép bắt gói tin bằng `tcpdump` / Wireshark trực tiếp trên giao diện `lo`.

```mermaid
flowchart LR
    TOPO["topologies/*.json (Cau hinh mang)"] --> SIM["simulator.py (Dieu phoi & Cross-check)"]
    TOPO --> DIJK["dijkstra.py (Link State - Min-Heap)"]
    SIM -->|"spawn (subprocess)"| RX["Router X (127.0.0.1:5001)"]
    SIM -->|"spawn (subprocess)"| RY["Router Y (127.0.0.1:5002)"]
    SIM -->|"spawn (subprocess)"| RZ["Router Z (127.0.0.1:5003)"]
    RX <-->|"UDP JSON (DV_UPDATE)"| RY
    RY <-->|"UDP JSON (DV_UPDATE)"| RZ
    RX <-->|"UDP JSON (DV_UPDATE)"| RZ
    SIM -->|"UDP LINK_UPDATE / SHUTDOWN"| RX
    SIM -->|"UDP LINK_UPDATE / SHUTDOWN"| RY
    RX --> LOGS["logs/final_dv_ID.json & router_ID.log"]
    RY --> LOGS
    RZ --> LOGS
    LOGS --> SIM
    DIJK --> SIM
```

### Phân tách trách nhiệm các mô-đun

| Tệp mã nguồn | Thành viên phụ trách | Trách nhiệm chính |
| :--- | :--- | :--- |
| `src/dijkstra.py` | Sinh viên A | Cài đặt thuật toán Link State (Dijkstra dùng `heapq`), truy vết `next_hop`, xuất hàm `compute_all_shortest_paths(topology)` và hỗ trợ chạy CLI độc lập. |
| `src/router.py` | Sinh viên A | Cài đặt lớp `Router` và tiến trình độc lập: socket UDP, vòng lặp 3 pha theo round, Bellman-Ford, Poisoned Reverse, đồng bộ round, xử lý `LINK_UPDATE`/`SHUTDOWN` và xuất `logs/final_dv_<ID>.json`. |
| `src/utils.py` | Sinh viên B | Đọc/kiểm tra hợp lệ topology JSON, giới hạn an toàn `127.0.0.1:5001-5010`, dựng danh sách kề vô hướng, mã hóa/giải mã gói UDP UTF-8, định dạng bảng định tuyến và lưu/đọc JSON kết quả cuối. |
| `src/simulator.py` | Sinh viên B | Điều phối đa tiến trình router (`subprocess.Popen`), gửi gói `LINK_UPDATE` đúng kịch bản và tự động cross-check kết quả Distance Vector với Dijkstra. |

### Lựa chọn giao thức UDP (`SOCK_DGRAM`) và xử lý cổng

- **Vì sao dùng UDP thay vì TCP:** Tương tự giao thức RIP (UDP cổng 520), các bản tin Distance Vector có kích thước nhỏ, chỉ trao đổi với hàng xóm trực tiếp (1 hop) và được phát lặp lại định kỳ theo cơ chế *Soft-State*. UDP loại bỏ chi phí bắt tay 3 bước và trạng thái kết nối TCP, phản ánh đúng tính bất đồng bộ của tầng định tuyến.
- **Không bật `SO_REUSEADDR` trên socket UDP:** Trong quá trình kiểm thử tích hợp trên nhân Linux 6.18 (WSL2), nhóm phát hiện việc đặt `SO_REUSEADDR = 1` cho phép hai tiến trình `router.py` cùng `bind()` thành công vào `127.0.0.1:5001`, gây rủi ro nhận nhầm gói tin âm thầm. Do UDP **không có trạng thái `TIME_WAIT`** như TCP, việc bỏ `SO_REUSEADDR` vừa cho phép bind lại ngay sau khi tiến trình cũ thoát, vừa giúp hệ điều hành trả lỗi `[Errno 98] Address already in use` để phát hiện xung đột cổng tức thì. Khi `bind()` lỗi, tiến trình in thông báo ra `stderr` và thoát với mã `1` mà không ghi đè tệp `logs/final_dv_<ID>.json` hiện có.

---

## 3.2. Đặc tả tệp cấu hình và định dạng bản tin (Interface Contract)

Toàn bộ giao tiếp giữa `router.py`, `simulator.py`, `dijkstra.py` và `utils.py` tuân thủ cố định hợp đồng dữ liệu trong `AGENTS.md`:

### Tệp cấu hình Topology (`topologies/topo_3nodes.json`)

Mọi liên kết trong đồ thị đều là **vô hướng** (hai chiều với cùng chi phí `cost`), `infinity` là ngưỡng chặn trên biểu diễn trạng thái không tới được:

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

Hàm `load_topology()` trong `src/utils.py` xác thực bắt buộc: `host == "127.0.0.1"`, cổng nguyên không trùng lặp trong đoạn `[5001, 5010]`, không có khuyên tự nối (self-loop), không có cạnh trùng và chi phí không âm.

### Ba loại bản tin UDP (JSON mã hóa UTF-8)

1. **`DV_UPDATE`** — Trao đổi Distance Vector giữa hai router hàng xóm:
   ```json
   {
     "type": "DV_UPDATE",
     "sender": "Y",
     "round": 1,
     "poisoned_reverse": false,
     "vector": { "X": 4, "Y": 0, "Z": 1 }
   }
   ```
2. **`LINK_UPDATE`** — Lệnh thay đổi chi phí liên kết gửi tới cả 2 đầu mút cạnh:
   ```json
   { "type": "LINK_UPDATE", "neighbor": "X", "new_cost": 60 }
   ```
3. **`SHUTDOWN`** — Lệnh kết thúc gọn gàng, lưu kết quả cuối và đóng socket:
   ```json
   { "type": "SHUTDOWN" }
   ```

### Tệp kết quả cuối (`logs/final_dv_<NODE_ID>.json`)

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

### Giao diện dòng lệnh (CLI)

| Mô-đun | Cú pháp CLI |
| :--- | :--- |
| `src/dijkstra.py` | `python3 src/dijkstra.py --topology <PATH> [--source <NODE_ID>]` |
| `src/router.py` | `python3 src/router.py --id <NODE_ID> --topology <PATH> [--poisoned-reverse] [--interval <SEC>] [--rounds <N>] [--log-dir <DIR>]` |
| `src/simulator.py` | `python3 src/simulator.py --topology <PATH> [--poisoned-reverse] [--interval <SEC>] [--rounds <N>] [--change-link <U> <V> <NEW_COST> --change-at-round <R>]` |

---

## 3.3. Thiết kế tiến trình Router (`src/router.py`) và cơ chế đồng bộ vòng

Mỗi tiến trình `Router` vận hành theo chu kỳ **round** cố định (`interval = 0.5s` mặc định; có thể đặt `1.0s` khi live demo) với 3 pha tuần tự: **Send → Receive → Recompute & Print**.

```mermaid
flowchart TD
    START["Khoi tao Router & bind UDP"] --> SYNC["Cua so dong bo khoi dong (MAX_STARTUP_DELAY=0.2s)"]
    SYNC --> LOOP{"round_num <= max_rounds va chua SHUTDOWN?"}
    LOOP -->|"Co"| SEND["Pha 1: Gui DV_UPDATE (co/khong Poisoned Reverse)"]
    SEND --> FLUSH["Ap dung goi round_num trong bo dem future_dvs"]
    FLUSH --> RECV["Pha 2: select.select() toi round_deadline + rut can buffer"]
    RECV --> STOPCHECK{"Da nhan SHUTDOWN?"}
    STOPCHECK -->|"Khong"| COMP["Pha 3: Tinh Bellman-Ford & kiem tra hoi tu 3 round"]
    COMP --> PRINT["In bang dinh tuyen (UPDATED/STABLE) & ghi router_ID.log"]
    PRINT --> LOOP
    STOPCHECK -->|"Co"| SAVE["Luu logs/final_dv_ID.json & dong socket"]
    LOOP -->|"Khong"| SAVE
```

### Cấu trúc trạng thái và quy tắc cập nhật Bellman-Ford

- **Khởi tạo bảng hàng xóm `neighbor_dvs`:** Với mỗi hàng xóm `v`, đặt `neighbor_dvs[v][v] = 0` và mọi đích khác bằng `infinity`. Cách khởi tạo này đảm bảo liên kết trực tiếp `c(self, v)` không bị tạm thời đánh mất trước khi gói `DV_UPDATE` đầu tiên từ `v` tới.
- **Khởi tạo `prev_table = None`:** Giúp Round 1 luôn in `Status: UPDATED` đúng chuẩn ví dụ mục 3.4 của `AGENTS.md`.
- **Phương trình Bellman-Ford trong `recompute_routing_table()`:**
  - Nếu `dest == self.node_id`: `cost = 0`, `next_hop = self.node_id`.
  - Với mọi đích khác: duyệt danh sách hàng xóm **đã sắp xếp theo thứ tự bảng chữ cái** (`sorted(self.neighbors.keys())`) để chọn `next_hop` nhất quán khi hòa chi phí. Bỏ qua mọi nhánh có `link_cost >= infinity` hoặc `nbr_cost >= infinity`.
- **Lọc dữ liệu đầu vào (`_sanitize_vector`):** Khi nhận `DV_UPDATE`, mọi giá trị chi phí không phải số (`bool`, chuỗi, `None`) hoặc âm đều bị thay bằng `self.infinity`; giá trị vượt ngưỡng được kẹp trần về `self.infinity`. Các gói JSON hỏng định dạng bị bỏ qua an toàn thay vì làm dừng tiến trình.
- **Tiêu chuẩn hội tụ 3 round:** `stable_streak` tăng thêm 1 mỗi round bảng không đổi (`STABLE`) và đặt lại về 0 khi có thay đổi (`UPDATED`). Khi `stable_streak == 3` (`CONVERGENCE_STABLE_ROUNDS`), router ghi nhận `converged_round = round_num`. Nếu kết thúc sớm do `SHUTDOWN`, `SIGINT` hoặc `SIGTERM`, khối `finally` vẫn đảm bảo lưu `logs/final_dv_<ID>.json` (`converged_round = -1` nếu chưa kịp ổn định 3 round).

### Các cơ chế đồng bộ & xử lý Race Condition (hoàn thiện Ngày 3)

Trong môi trường đa tiến trình thực tế trên OS scheduler, các router không bắt đầu và kết thúc round tại cùng một micro-giây. Nhóm triển khai 3 cơ chế bảo vệ trong `src/router.py`:

1. **Cửa sổ đồng bộ khởi động (`MAX_STARTUP_DELAY = 0.2s`):** Ngay sau `sock.bind()`, router chờ tối đa `min(0.2, interval * 0.5)` trước khi phát Round 1. Nhờ đó các tiến trình khởi chạy sau kịp gắn cổng UDP, tránh mất các gói `DV_UPDATE` đầu tiên.
2. **Neo mốc deadline tuyệt đối & rút cạn buffer (`receive_packets_until`):** Thời hạn kết thúc round được neo cố định theo `loop_start + round_num * interval` bằng đồng hồ đơn điệu `time.monotonic()`, loại bỏ sai số trôi nhịp cộng dồn. Khi hết deadline, tiến trình thực hiện tối đa `MAX_DRAIN_PACKETS = 128` lượt đọc non-blocking (`select.select([sock], [], [], 0)`) để thu gọn các gói đã đến sát mốc hết giờ trong bộ đệm kernel.
3. **Bộ đệm đồng bộ theo round (`current_round`, `last_dv_round`, `future_dvs`):** Trong kiểm thử ban đầu, một tiến trình hơi nhanh có thể gửi gói `round r+1` lọt vào cuối `round r` của hàng xóm chậm hơn, khiến hai nút tự cộng dồn 2 bước nhảy trong cùng 1 round thực tế (làm Count-to-Infinity ở topo 3 nút chỉ hiện `6 → 8 → 10` trong ~26 round thay vì ~46 round). Giải pháp giữ lại các gói có `pkt_round > current_round` trong `future_dvs` và chỉ áp dụng qua `_flush_pending_dvs()` sau khi router đã phát xong vector của `round_num` (Pha 1). Đồng thời, các gói đến trễ có `pkt_round < last_dv_round[sender]` bị loại bỏ để không ghi đè thông tin mới hơn.

---

## 3.4. Thuật toán Poisoned Reverse và đối chiếu Link State (`src/dijkstra.py`)

### Cơ chế Poisoned Reverse trong `build_dv_vector_for_neighbor()`

Khi cờ `--poisoned-reverse` được bật, trước khi gửi gói `DV_UPDATE` riêng cho từng hàng xóm `neighbor_id`, router áp dụng đúng quy tắc:

```python
if (
    self.poisoned_reverse
    and self.next_hop[dest] == neighbor_id
    and dest != neighbor_id
    and dest != self.node_id
):
    vector[dest] = self.infinity
else:
    vector[dest] = self.dist[dest]
```

**Minh họa trên topo 3 nút `X–Y–Z`:** Ở trạng thái hội tụ ban đầu, nút `Z` đi tới `X` qua `Y` (`cost = 5`, `next_hop["X"] = "Y"`). Khi gửi `DV_UPDATE` cho `Y`, `Z` đặt `"X": 100` (vô cùng) nhưng vẫn giữ `"Y": 1` và `"Z": 0`; ngược lại, khi gửi trực tiếp cho `X`, `Z` không poison mà vẫn gửi `"X": 5`. Khi chi phí `c(X, Y)` tăng đột biến lên `60`, `Y` tính đường qua `Z` thấy `1 + 100 = 101 >= infinity` nên lập tức bỏ qua đường vòng qua `Z` và chuyển thẳng về `d_Y(X) = 60` (`next_hop = X`).

### Thuật toán Link State (Dijkstra) trong `src/dijkstra.py`

Mô-đun `src/dijkstra.py` đóng vai trò chuẩn đối chiếu tập trung (Global Routing Oracle):

- **Tái sử dụng danh sách kề (tối ưu Ngày 3):** Hàm `compute_all_shortest_paths(topology)` chỉ gọi `build_adjacency(topology)` **một lần duy nhất** rồi truyền `adj` vào hàm lõi `_run_dijkstra_from_adj(adj, source, infinity)` cho toàn bộ `|N|` nút nguồn, giảm chi phí dựng đồ thị từ `O(|N|·(|N| + |E|))` xuống `O(|N| + |E|)`.
- **Hàng đợi ưu tiên Min-Heap (`heapq`):** Duy trì các cặp `(cur_dist, u)` với độ phức tạp `O(|E| log |N|)` cho mỗi nút nguồn. Do `heapq` của Python không có thao tác `decrease-key`, mỗi khi làm mịn (relaxation) tìm được đường ngắn hơn, thuật toán đẩy bản ghi mới vào heap và **bỏ qua bản ghi cũ (stale entry)** khi `cur_dist > dist[u]`.
- **Xử lý cạnh đứt và truy vết `next_hop`:** Mọi cạnh có trọng số `>= infinity` được xem là không khả dụng; sau vòng lặp, nút có khoảng cách `>= infinity` được chuẩn hóa về `(infinity, None)`. Hàm `get_next_hop(source, dest, prev)` lần ngược con trỏ tiền nhiệm `prev` từ `dest` cho tới nút hàng xóm đầu tiên kề trực tiếp với `source`.

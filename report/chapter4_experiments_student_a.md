# CHƯƠNG 4: KẾT QUẢ THỰC NGHIỆM VÀ ĐÁNH GIÁ (PHẦN SINH VIÊN A)

> *Ghi chú phạm vi:* Tài liệu này trình bày các số liệu thực nghiệm, bảng đối chiếu Dijkstra vs. Distance Vector và log bảng định tuyến do **Sinh viên A** trực tiếp chạy và trích xuất từ `src/dijkstra.py` và `src/router.py` (nhánh `feat/day3-sync-opt`). Mục `4.6` chừa sẵn vị trí tích hợp ảnh chụp Wireshark `.pcap`, thống kê băng thông và biểu đồ hội tụ do **Sinh viên B** thực hiện.

---

## 4.1. Môi trường và danh mục kịch bản thực nghiệm

- **Hệ điều hành:** Ubuntu Linux trên WSL2 (`Linux 6.18.58.1-microsoft-standard-WSL2`, `x86_64`).
- **Ngôn ngữ & thư viện:** `Python 3.14.4` (chỉ dùng Python Standard Library cho `src/`).
- **Mạng mô phỏng:** Giao diện loopback `lo` (`127.0.0.1`), cổng UDP `5001`–`5006`.
- **Công cụ kiểm chứng:** Tiến trình `src/router.py` độc lập (1 PID/nút) đối chiếu với `compute_all_shortest_paths()` trong `src/dijkstra.py`.

| Kịch bản | Topology | Tham số chính | Mục tiêu kiểm chứng |
| :--- | :--- | :--- | :--- |
| **Kịch bản 1** | `topo_6nodes.json` (6 nút `U..Z`, `INF=100`) | `interval=0.15s`, `rounds=10` | Đối chiếu 100% chi phí hội tụ giữa DV (6 tiến trình) và Dijkstra (36 cặp nút). |
| **Kịch bản 2** | `topo_3nodes.json` (`X–Y=4, Y–Z=1, X–Z=50, INF=100`) | Không PR, `interval=0.06s`, `rounds=60`, `LINK_UPDATE X–Y=60` | Tái hiện hiện tượng Count-to-Infinity qua từng round. |
| **Kịch bản 3** | `topo_3nodes.json` (`INF=100`) | `--poisoned-reverse`, `interval=0.06s`, `rounds=15`, `LINK_UPDATE X–Y=60` | Định lượng tốc độ hội tụ và hiệu quả giảm vòng lặp của Poisoned Reverse. |
| **Kịch bản 4** | Đồ thị đứt liên kết (`X–Y=4, Y–Z=1, X–Z=30, INF=30`) | So sánh Không PR vs. Có PR, `LINK_UPDATE X–Y=30` | Kiểm chứng hành vi đếm chạm trần `infinity` khi không còn đường dự phòng. |
| **Kịch bản 5** | Vòng lặp 3 nút (`W–X=1, X–Y=1, Y–Z=1, Z–X=5, INF=20`) | `--poisoned-reverse`, `LINK_UPDATE W–X=20` | Chứng minh thực nghiệm giới hạn Poisoned Reverse trước vòng lặp 3 nút. |

*(Lưu ý thời điểm `LINK_UPDATE`: do độ trễ khởi động tiến trình Python con khi chạy `interval` nhỏ `0.04s–0.06s`, gói `LINK_UPDATE` được router tiếp nhận và phản ánh ở Round 4 trong Kịch bản 2–3 và ở Round 3 trong Kịch bản 4–5.)*

---

## 4.2. Kịch bản 1 — Đối chiếu Distance Vector và Dijkstra trên đồ thị 6 nút

Cả 6 tiến trình `U, V, W, X, Y, Z` đều thoát với mã `0` và đạt trạng thái hội tụ (3 round `STABLE` liên tiếp) ở Round 4–5:

| Nút | U | V | W | X | Y | Z |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`converged_round`** | 5 | 5 | 5 | 4 | 4 | 5 |

### Bảng đối chiếu toàn bộ 36 cặp `(source, dest)` (DV vs. Dijkstra)

| Nguồn \ Đích | U | V | W | X | Y | Z |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **U** | DV: `0 (U)` / LS: `0 (U)` | DV: `2 (V)` / LS: `2 (V)` | DV: `3 (X)` / LS: `3 (X)` | DV: `1 (X)` / LS: `1 (X)` | DV: `2 (X)` / LS: `2 (X)` | DV: `4 (X)` / LS: `4 (X)` |
| **V** | DV: `2 (U)` / LS: `2 (U)` | DV: `0 (V)` / LS: `0 (V)` | DV: `3 (W)` / LS: `3 (W)` | DV: `2 (X)` / LS: `2 (X)` | DV: `3 (X)` / LS: `3 (X)` | DV: `5 (X)` / LS: `5 (X)` |
| **W** | DV: `3 (Y)` / LS: `3 (Y)` | DV: `3 (V)` / LS: `3 (V)` | DV: `0 (W)` / LS: `0 (W)` | DV: `2 (Y)` / LS: `2 (Y)` | DV: `1 (Y)` / LS: `1 (Y)` | DV: `3 (Y)` / LS: `3 (Y)` |
| **X** | DV: `1 (U)` / LS: `1 (U)` | DV: `2 (V)` / LS: `2 (V)` | DV: `2 (Y)` / LS: `2 (Y)` | DV: `0 (X)` / LS: `0 (X)` | DV: `1 (Y)` / LS: `1 (Y)` | DV: `3 (Y)` / LS: `3 (Y)` |
| **Y** | DV: `2 (X)` / LS: `2 (X)` | DV: `3 (X)` / LS: `3 (X)` | DV: `1 (W)` / LS: `1 (W)` | DV: `1 (X)` / LS: `1 (X)` | DV: `0 (Y)` / LS: `0 (Y)` | DV: `2 (Z)` / LS: `2 (Z)` |
| **Z** | DV: `4 (Y)` / LS: `4 (Y)` | DV: `5 (Y)` / LS: `5 (Y)` | DV: `3 (Y)` / LS: `3 (Y)` | DV: `3 (Y)` / LS: `3 (Y)` | DV: `2 (Y)` / LS: `2 (Y)` | DV: `0 (Z)` / LS: `0 (Z)` |

**Kết quả Cross-check:** `36/36` cặp (**100%**) trùng khớp tuyệt đối cả về chi phí tối ưu (`dv_cost == dijkstra_cost`) lẫn `next_hop` (do cả hai mô-đun đều duyệt hàng xóm theo thứ tự tên nút tăng dần khi hòa chi phí).

### Trích xuất log thực tế tại Nút `U` (Round 1 và khi hội tụ Round 5)

```text
=== [Node U] Round 1 ===
Dest | Cost | Next Hop
-----+------+---------
U    | 0    | U
V    | 2    | V
W    | 4    | X
X    | 1    | X
Y    | 2    | X
Z    | 10   | W
Status: UPDATED

=== [Node U] Round 5 ===
Dest | Cost | Next Hop
-----+------+---------
U    | 0    | U
V    | 2    | V
W    | 3    | X
X    | 1    | X
Y    | 2    | X
Z    | 4    | X
Status: STABLE
```

Ở Round 1, `U` mới chỉ nhận đường tạm tới `Z` qua `W` với chi phí `10` (`c(U,W) + c(W,Z) = 5 + 5`). Ngay khi vector cập nhật lan qua `X` và `Y`, `U` tối ưu đường đi `U → X → Y → W` (`cost = 3`) và `U → X → Y → Z` (`cost = 4`), hội tụ hoàn toàn ở Round 5.

---

## 4.3. Kịch bản 2 — Hiện tượng Count-to-Infinity (không dùng Poisoned Reverse)

Cả 3 nút hội tụ ban đầu ở Round 1–3 (`d_Y(X) = 4 (X)`, `d_Z(X) = 5 (Y)`). Tại **Round 4**, sự kiện `LINK_UPDATE` nâng trọng số liên kết `c(X, Y)` từ `4` lên `60`. Do không dùng Poisoned Reverse, `Z` vẫn quảng bá `d_Z(X) = 5` sang `Y`, khiến `Y` và `Z` rơi vào vòng lặp định tuyến 2 nút kéo dài **46 round** (`Round 4 → Round 50`):

| Round | `d_X(Y)` (Next Hop) | `d_Y(X)` (Next Hop) | Trạng thái `Y` | `d_Z(X)` (Next Hop) | Trạng thái `Z` | Ghi chú diễn biến |
| :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| 1–3 | `4 (Y)` | `4 (X)` | UPDATED→STABLE | `5 (Y)` | UPDATED→STABLE | Hội tụ ban đầu. |
| **4** | `51 (Z)` | **`6 (Z)`** | `UPDATED` | `5 (Y)` | `STABLE` | Nhận `LINK_UPDATE X–Y=60`; `Y` tính `1+5=6` qua `Z`. |
| 5 | `51 (Z)` | `6 (Z)` | `STABLE` | **`7 (Y)`** | `UPDATED` | `Z` nhận `d_Y(X)=6`, tăng lên `1+6=7` qua `Y`. |
| 6 | `51 (Z)` | **`8 (Z)`** | `UPDATED` | `7 (Y)` | `STABLE` | Bắt đầu "đá bóng qua lại" `+1` mỗi bước. |
| 7 | `51 (Z)` | `8 (Z)` | `STABLE` | **`9 (Y)`** | `UPDATED` | Vòng lặp `Y ↔ Z` tiếp diễn. |
| 8 | `51 (Z)` | **`10 (Z)`** | `UPDATED` | `9 (Y)` | `STABLE` | — |
| ... | ... | ... | ... | ... | ... | Tăng tuần tự `11, 12, ..., 47` (Round 9–45). |
| 46 | `51 (Z)` | `48 (Z)` | `UPDATED` | `47 (Y)` | `STABLE` | Vẫn mắc kẹt trong vòng lặp. |
| 47 | `51 (Z)` | `48 (Z)` | `STABLE` | `49 (Y)` | `UPDATED` | Vòng cuối trước khi vượt ngưỡng `50`. |
| 48 | `51 (Z)` | `50 (Z)` | `UPDATED` | `49 (Y)` | `STABLE` | `Y` tăng lên `50`. |
| **49** | `51 (Z)` | `50 (Z)` | `STABLE` | **`50 (X)`** | `UPDATED` | `1+50=51 > 50`: `Z` thoát vòng lặp, đi thẳng tới `X`! |
| **50** | `51 (Z)` | **`51 (Z)`** | `UPDATED` | `50 (X)` | `STABLE` | `Y` cập nhật chi phí tối ưu cuối cùng `1+50=51`. |
| 52 | `51 (Z)` | `51 (Z)` | `STABLE` | **`50 (X)`** | `STABLE` | Nút `Z` công bố hội tụ (`converged_round = 52`). |
| 53 | `51 (Z)` | `51 (Z)` | `STABLE` | `50 (X)` | `STABLE` | Nút `Y` công bố hội tụ (`converged_round = 53`). |

*(Nút `X` hội tụ ngay ở `converged_round = 7` vì `X` tính `c(X, Z) + d_Z(Y) = 50 + 1 = 51` qua `Z` ngay tại Round 4.)*

### Trích xuất `router_Y.log` (thời điểm phát sinh và thoát vòng lặp)

```text
=== [Node Y] Round 4 ===
Dest | Cost | Next Hop
-----+------+---------
X    | 6    | Z
Y    | 0    | Y
Z    | 1    | Z
Status: UPDATED

=== [Node Y] Round 6 ===
Dest | Cost | Next Hop
-----+------+---------
X    | 8    | Z
Y    | 0    | Y
Z    | 1    | Z
Status: UPDATED

=== [Node Y] Round 50 ===
Dest | Cost | Next Hop
-----+------+---------
X    | 51   | Z
Y    | 0    | Y
Z    | 1    | Z
Status: UPDATED

=== [Node Y] Round 52 ===
Dest | Cost | Next Hop
-----+------+---------
X    | 51   | Z
Y    | 0    | Y
Z    | 1    | Z
Status: STABLE
```

### Đối chiếu ma trận cuối cùng với Dijkstra (sau khi `c(X, Y) = 60`)

| Nguồn \ Đích | X | Y | Z |
| :--- | :---: | :---: | :---: |
| **X** | DV: `0 (X)` / LS: `0 (X)` | DV: `51 (Z)` / LS: `51 (Z)` | DV: `50 (Z)` / LS: `50 (Z)` |
| **Y** | DV: `51 (Z)` / LS: `51 (Z)` | DV: `0 (Y)` / LS: `0 (Y)` | DV: `1 (Z)` / LS: `1 (Z)` |
| **Z** | DV: `50 (X)` / LS: `50 (X)` | DV: `1 (Y)` / LS: `1 (Y)` | DV: `0 (Z)` / LS: `0 (Z)` |

---

## 4.4. Kịch bản 3 — Hiệu năng khắc phục của Poisoned Reverse

Thực hiện lại đúng kịch bản tăng `c(X, Y) = 60` với cờ `--poisoned-reverse`. Do `Z` luôn quảng bá `d_Z(X) = 100` (vô cùng) sang cho `Y`, vòng lặp `Y ↔ Z` bị triệt tiêu hoàn toàn:

| Round | `d_X(Y)` (Next Hop) | `d_Y(X)` (Next Hop) | Trạng thái `Y` | `d_Z(X)` (Next Hop) | Trạng thái `Z` | Ghi chú diễn biến |
| :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| 1–3 | `4 (Y)` | `4 (X)` | UPDATED→STABLE | `5 (Y)` | UPDATED→STABLE | Hội tụ ban đầu; `Z` poison `X=100` khi gửi cho `Y`. |
| **4** | `51 (Z)` | **`60 (X)`** | `UPDATED` | `5 (Y)` | `STABLE` | `Y` thấy `1+100 >= 100`, chọn thẳng `X` (`cost=60`). |
| **5** | `51 (Z)` | `60 (X)` | `STABLE` | **`50 (X)`** | `UPDATED` | `Z` thấy `1+60=61 > 50`, chuyển sang đi thẳng `X`. |
| **6** | `51 (Z)` | **`51 (Z)`** | `UPDATED` | `50 (X)` | `STABLE` | `Z` ngừng poison `X`; `Y` nhận `d_Z(X)=50`, cập nhật `51`. |
| 7 | `51 (Z)` | `51 (Z)` | `STABLE` | `50 (X)` | `STABLE` | Nút `X` hội tụ (`converged_round = 7`). |
| 8 | `51 (Z)` | `51 (Z)` | `STABLE` | `50 (X)` | `STABLE` | Nút `Z` hội tụ (`converged_round = 8`). |
| 9 | `51 (Z)` | `51 (Z)` | `STABLE` | `50 (X)` | `STABLE` | Nút `Y` hội tụ (`converged_round = 9`). |

### Trích xuất `router_Y.log` (khi bật `--poisoned-reverse`)

```text
=== [Node Y] Round 4 ===
Dest | Cost | Next Hop
-----+------+---------
X    | 60   | X
Y    | 0    | Y
Z    | 1    | Z
Status: UPDATED

=== [Node Y] Round 6 ===
Dest | Cost | Next Hop
-----+------+---------
X    | 51   | Z
Y    | 0    | Y
Z    | 1    | Z
Status: UPDATED

=== [Node Y] Round 7 ===
Dest | Cost | Next Hop
-----+------+---------
X    | 51   | Z
Y    | 0    | Y
Z    | 1    | Z
Status: STABLE
```

### Bảng so sánh định lượng: DV thuần túy vs. Poisoned Reverse (`topo_3nodes.json`)

| Chỉ số đánh giá | DV thuần túy (Không PR) | DV + Poisoned Reverse | Mức độ cải thiện |
| :--- | :---: | :---: | :--- |
| Round nhận `LINK_UPDATE` (`X–Y=60`) | Round 4 | Round 4 | — |
| Round giá trị bảng ổn định cuối | Round 50 | Round 6 | Nhanh hơn **23 lần** (`46` vs. `2` round) |
| `converged_round` toàn mạng (3 round `STABLE`) | `X: 7, Y: 53, Z: 52` | `X: 7, Y: 9, Z: 8` | Giảm từ `49` xuống `5` round (**~9,8 lần**) |
| Số bản tin `DV_UPDATE` ước tính từ Round 4 đến hội tụ* | `49 × 6 = 294` gói | `5 × 6 = 30` gói | Giảm **~89,8%** lưu lượng điều khiển |
| Khớp chi phí tối ưu với Dijkstra | `9/9` (100%) | `9/9` (100%) | Chính xác tuyệt đối |

*\*Ước tính lý thuyết cho đồ thị 3 nút đầy đủ (3 cạnh vô hướng × 2 chiều = 6 bản tin `DV_UPDATE`/round). Số gói thực tế chính xác sẽ được Sinh viên B đối chiếu lại từ tệp `.pcap` bằng Wireshark ở mục `4.6`.*

---

## 4.5. Thử nghiệm mở rộng — Đứt liên kết hoàn toàn và giới hạn vòng lặp 3 nút

### Kịch bản 4: Đứt liên kết khi không có đường dự phòng (`infinity = 30`)

Trên đồ thị `X–Y = 4`, `Y–Z = 1`, `X–Z = 30` (`infinity = 30`), khi cắt liên kết `X–Y` (`new_cost = 30`) ở Round 3:

- **Không dùng PR:** `Y` và `Z` đếm lần lượt lên tận ngưỡng trần `30`:
  - `Y → X`: `4 (X) → 6 (Z) → 8 (Z) → ... → 28 (Z) → 30 (-)` (`converged_round = 30`).
  - `Z → X`: `5 (Y) → 7 (Y) → 9 (Y) → ... → 29 (Y) → 30 (-)` (`converged_round = 31`).
- **Có bật `--poisoned-reverse`:**
  - `Y → X` nhảy thẳng `4 (X) → 30 (-)` ở Round 3 (`converged_round = 6`).
  - `Z → X` nhảy thẳng `5 (Y) → 30 (-)` ở Round 4 (`converged_round = 7`).

Cả hai chế độ đều khớp Dijkstra sau sự cố (`cost = 30`, `next_hop = None`), nhưng Poisoned Reverse tránh hoàn toàn quá trình đếm chạm ngưỡng vô cùng.

### Kịch bản 5: Chứng minh giới hạn vòng lặp 3 nút của Poisoned Reverse

Để kiểm chứng rằng Poisoned Reverse chỉ triệt tiêu vòng lặp 2 nút, nhóm dựng đồ thị 4 nút `W–X = 1`, `X–Y = 1`, `Y–Z = 1`, `Z–X = 5` với `infinity = 20`. Ở trạng thái ổn định ban đầu (Round 2), đường tới `W` tạo thành chuỗi `X → W (1)`, `Y → X → W (2)`, `Z → Y → X → W (3)`. Do đó `Z` **chỉ poison `W` với `Y`** mà vẫn quảng bá trung thực `d_Z(W) = 3` sang cho `X`.

Khi cắt liên kết `W–X` (`new_cost = 20`) ở **Round 3** dù đang bật `--poisoned-reverse`:

| Round | `d_X(W)` (Next Hop) | `d_Y(W)` (Next Hop) | `d_Z(W)` (Next Hop) | Giải thích hiện tượng |
| :---: | :---: | :---: | :---: | :--- |
| 1 | `1 (W)` | `2 (X)` | `6 (X)` | `Z` tạm đi qua cạnh trực tiếp `Z–X (5)`. |
| 2 | `1 (W)` | `2 (X)` | `3 (Y)` | `Z` đổi sang `Y` (`1+2=3`); chỉ poison `Y`, không poison `X`! |
| **3** | **`8 (Z)`** | `2 (X)` | `3 (Y)` | Đứt `W–X`: `X` tin `d_Z(W)=3`, chọn `5+3=8` qua `Z`! |
| 4 | `8 (Z)` | **`9 (X)`** | `3 (Y)` | `Y` nhận `8` từ `X`, tăng lên `1+8=9`. |
| 5 | `8 (Z)` | `9 (X)` | **`10 (Y)`** | `Z` nhận `9` từ `Y`, tăng lên `1+9=10`. |
| **6** | **`15 (Z)`** | `9 (X)` | `10 (Y)` | Vòng lặp `X → Z → Y → X` quay lại `X`: `5+10=15`! |
| 7 | `15 (Z)` | **`16 (X)`** | `10 (Y)` | Tiếp tục tăng `+7` mỗi chu kỳ 3 nút. |
| 8 | `15 (Z)` | `16 (X)` | **`17 (Y)`** | — |
| 9 | **`20 (-)`** | `16 (X)` | `17 (Y)` | `5+17=22 >= 20`: `X` chạm ngưỡng trần vô cùng. |
| 10 | `20 (-)` | **`20 (-)`** | `17 (Y)` | `Y` chạm ngưỡng trần vô cùng. |
| 11 | `20 (-)` | `20 (-)` | **`20 (-)`** | Toàn mạng thoát vòng lặp nhờ chặn `infinity = 20`. |

*(Kết quả cuối: `converged_round = {'W': 6, 'X': 12, 'Y': 13, 'Z': 14}`, khớp 100% Dijkstra.)*

Kết quả này giải thích trực quan vì sao trong thực tế, giao thức RIP bắt buộc phải giới hạn `Infinity Metric = 16 hops` và kết hợp thêm cơ chế *Hold-down Timers* bên cạnh Poisoned Reverse.

---

## 4.6. Phần tích hợp của Sinh viên B (Placeholder)

- [ ] **Ảnh chụp Wireshark (`.pcap`):**
  - `captures/01_dv_6nodes_normal.pcap` — Phân tích bản tin JSON `DV_UPDATE` bình thường.
  - `captures/02_count_to_infinity_no_pr.pcap` — Chuỗi gói `Y ↔ Z` tăng dần `5 → 6 → 7 → ... → 50`.
  - `captures/03_poisoned_reverse.pcap` — Gói `Z → Y` chứa trường `"X": 100` (Infinity).
- [ ] **Bảng thống kê băng thông & số gói thực tế:** Trích xuất từ `Statistics -> Capture File Properties` và `Statistics -> Conversations -> UDP` để đối chiếu với số liệu ước tính tại mục `4.4`.
- [ ] **Biểu đồ hội tụ `matplotlib`:** Đồ thị `d_Y(X)` theo `Round` so sánh DV thuần túy và Poisoned Reverse.
- [ ] **Đánh giá liên hệ thực nghiệm với lý thuyết (Kurose & Ross Section 5.2).**

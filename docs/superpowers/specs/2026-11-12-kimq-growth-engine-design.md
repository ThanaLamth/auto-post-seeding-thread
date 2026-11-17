# KimQ Growth Engine — Design Spec

- Ngày: 2026-11-12
- Trạng thái: Draft — chờ duyệt
- Tham chiếu: whiteboard "KimQ - Branding: Loop + Machine Learning", repo `coreyhaines31/marketingskills` (product-marketing, marketing-loops, social)

## 1. Mục tiêu

Hệ thống AI chạy **100% tự động** trên tài sản sở hữu của KimQ: tự nghiên cứu bài viral, tự tạo content, tự đăng, tự trả lời comment, tự đo kết quả và tự cải thiện hằng ngày bằng loop + machine learning — để kéo traffic về sản phẩm **KimQ Studio** (https://studio.kimq.tech/).

**Thước đo thành công (North Star):** số lượt click/phiên truy cập về studio.kimq.tech có nguồn từ social mỗi tuần, đo bằng link UTM + GA4 (`G-5YDDS9YPER`).

Chỉ số phụ: reward trung bình 7 ngày tăng theo tuần; ≥90% bài qua cổng QC không phải viết lại quá 2 lần; 0 acc bị khóa.

## 1b. Sản phẩm

KimQ Studio là web app tạo ảnh và video bằng AI với câu lệnh tiếng Việt và hàng trăm mẫu dùng thử ngay. Video 10–30 giây tạo từ mô tả hoặc từ một ảnh. Mẫu chia theo chủ đề: chân dung, sản phẩm/bán hàng, đồ ăn/quán xá, phim ngắn, vlog, thời trang, làm đẹp, dịp lễ, nghệ thuật, giáo dục, dịch vụ, thương hiệu. Người dùng có hạn mức lượt tạo mỗi ngày và để lại email để được nâng hạn mức.

Hành động mục tiêu của mọi bài: click vào studio.kimq.tech và thử tạo một ảnh/video. Content nên khoe kết quả tạo bằng chính KimQ Studio (trước/sau, câu lệnh tiếng Việt → kết quả) để người xem thấy ngay giá trị.

## 2. Phạm vi

### Trong phạm vi
- Mỗi nền tảng 2 tài khoản **công khai danh tính KimQ**: (A) trang/acc thương hiệu KimQ, (B) acc founder/nhân viên ghi rõ "làm tại KimQ" trong bio.
- **Mô hình đăng giai đoạn đầu (Threads trước):** chỉ **acc Threads KimQ (acc chính)** đăng bài, 1 bài/ngày cho toàn hệ thống. Các acc Threads khác trong hệ sinh thái không đăng bài, chỉ reply seeding (L6) dưới danh tính công khai của mình (bio ghi rõ liên quan KimQ hoặc brand của chủ dự án). Facebook/Instagram để giai đoạn 2.
- Đăng bài, comment ghim CTA, trả lời comment trên chính bài của KimQ.
- Research bài viral/đối thủ từ dữ liệu công khai, trong giới hạn ToS/rate limit.
- Học từ số liệu (bandit), tự cập nhật playbook/prompt có version và rollback.
- **Seeding minh bạch (L6):** tạo tín hiệu sớm và social proof bằng acc công khai danh tính KimQ, khách hàng thật và nhân viên thật. Giai đoạn này chạy thuần organic (cày chay).

### Ngoài phạm vi (không làm)
- Seeding: acc giả danh khách hàng, acc lập ra chỉ để seeding (không có danh tính thật), comment khen chung chung để tạo độ phổ biến giả. Seeding chéo giữa các acc thật trong hệ sinh thái (L6 S2) được phép.
- Tự động comment vào bài/thread/group của người ngoài hệ sinh thái.
- Đăng bài hoặc seeding qua trình duyệt antidetect (GenLogin/Agents Local) hay profile cá nhân điều khiển bằng trình duyệt. Chỉ dùng API chính thức.
- Chạy quảng cáo trả phí, thay đổi ngân sách.

### Để giai đoạn sau (có người duyệt)
- Growth: trả lời thread ngoài bằng acc KimQ (người duyệt).
- Product seeding với KOC/micro-creator có ghi rõ #ad.
- Boost bài trả phí.

## 3. Nền tảng & tài khoản

| Giai đoạn | Nền tảng | Acc chính (đăng bài) | Acc seeder | API |
|---|---|---|---|---|
| 1 | Threads | Threads KimQ | Các acc Threads trong hệ sinh thái | Threads API (`graph.threads.net`) |
| 2 | Facebook | Page KimQ | Page founder + Fanpage hệ sinh thái | Meta Graph API |
| 2 | Instagram | IG Business KimQ | (API không cho comment chéo) | Instagram Graph API |
| 3 | TikTok | KimQ | founder | TikTok Content Posting API (cần audit, nộp sớm) |
| 4 | YouTube Shorts, X | | | YouTube Data API, X API |

Threads API: tối đa 250 bài và 1.000 reply mỗi acc trong 24 giờ; bài/reply tạo qua 2 bước (tạo container → chờ ~30s → `threads_publish`); có `link_attachment` cho link, có keyword search cho research, có insights (views, likes, replies, reposts, quotes, shares); **không có API nhắn tin riêng**. Quyền cần: `threads_basic`, `threads_content_publish`, `threads_manage_replies`, `threads_read_replies`, `threads_manage_insights`, `threads_keyword_search`. Token dài hạn 60 ngày, hệ thống tự refresh trước hạn 7 ngày.

Ràng buộc: API Meta **không đăng được lên Facebook cá nhân** → acc B trên Facebook phải là Page. TikTok khi chưa audit chỉ đăng chế độ riêng tư.

## 4. Kiến trúc tổng quan

```
                    product-marketing.md (Brand Brain) — mọi agent đọc
                                     │
   MKT Team                                            Content Publisher
   Researcher → Strategist ──brief──►  Writer → Producer → Editor/QC → Scheduler → Community
       ▲            ▲                                                   │             │
       │            └──── Optimizer (bandit) ◄── Analyst ◄──── metrics ─┴── comments ─┘
       └──────────────── Learnings (ghi vào Brand Brain, có version)

   Seeder (L6) bám theo Scheduler: comment ghim, tương tác chéo A↔B, social proof, inbox, nhân viên share
   Reporter đọc Analyst → báo cáo ngày/tuần qua Telegram
   GUARDRAILS (bao toàn hệ thống): giới hạn bài/ngày · tự rollback · tự dừng acc · kill switch
```

- Các agent **không gọi trực tiếp nhau**; giao tiếp qua bảng Postgres (cột `status` + `run_after` làm hàng đợi). Redis chỉ thêm khi khối lượng job cần.
- Mỗi agent = một job Python, prompt riêng, chạy theo lịch (Windows Task Scheduler) hoặc theo trigger hàng đợi.
- LLM: gọi qua lớp `llm_client` dùng chung tới CLIProxyAPI (cùng config với Codex trên máy: `base_url` trong `~/.codex/config.toml`, key trong biến môi trường `CLIPROXYAPI_API_KEY`). QC dùng **model khác họ** với Writer.

| Vai trò | Model mặc định (CLIProxyAPI) |
|---|---|
| Writer, Strategist, Community | `claude-sonnet-5-5` → `claude-opus-5-5` → `claude-sonnet-4-6` |
| Editor/QC, claim check | `gemini-3.8-flash-high` → `gemini-4-argon-high` → `gemini-3.5-flash-lite` |
| Researcher, Optimizer (phân tích) | `claude-opus-5` → `claude-opus-5-5` → `gemini-4-argon-high` |
| Phân loại nhanh (triage comment, tag) | `claude-haiku-5-5` → `gemini-3.5-flash-lite` |

Mỗi vai trò có danh sách dự phòng: model đầu bị 429/cooldown thì gọi model kế tiếp; hết danh sách thì bỏ lượt và báo Telegram. Kiểm tra ngày 2026-11-12: proxy không có endpoint embeddings, toàn bộ model GPT (`gpt-6.1-sol`, `gpt-6-sol`, `gpt-6-astra`, `gpt-6.1-terra`, `gpt-6-luna`, `gpt-5.6-sol`) và model ảnh `gpt-image-*` đang 429 cooldown nên bị loại khỏi danh sách. Writer chỉ dùng họ Claude, QC chỉ dùng họ Gemini để luôn khác họ; nếu cả 3 model Gemini cùng lỗi thì QC giữ bài lại, không đăng. Producer không phụ thuộc model ảnh (card dựng từ ảnh thật trong `assets/showcase/`).

Model nằm trong `config/models.yaml` để đổi không cần sửa code.

## 5. Brand Brain — `product-marketing.md`

Theo chuẩn skill `product-marketing`. File nằm trong repo, mọi thay đổi có version + changelog.

Các mục:
1. Sản phẩm: KimQ Studio, công dụng, hạn mức miễn phí, link https://studio.kimq.tech/ và quy tắc gắn UTM theo kênh.
2. Khách hàng mục tiêu: nỗi đau, ngôn ngữ thật của khách (trích nguyên văn).
3. Định vị & khác biệt so với đối thủ.
4. Giọng văn: slogan "Ancient Wisdom · Modern Intelligence", màu `#C9A42A`/`#080808`, từ cấm.
5. **Claim được phép**: danh sách đóng. Agent chỉ được nói điều có trong danh sách.
6. FAQ chuẩn + mẫu câu trả lời (giá, ship, cách dùng, đổi trả).
7. **Learnings**: bảng `version | ngày | quy luật | bằng chứng | trạng thái`. Chỉ Optimizer được ghi.

Mục 1–6 do người viết, hệ thống **không được tự sửa**. Mục 7 hệ thống tự ghi.

## 6. Agents

| Bộ phận | Agent | Input | Output | Lịch |
|---|---|---|---|---|
| MKT | Researcher | Danh sách nguồn/hashtag/đối thủ | `outliers` + phân tích hook/format | Hằng tuần (CN) |
| MKT | Strategist | Brand Brain, outliers, lựa chọn bandit | `briefs` (chủ đề, arm, nền tảng, giờ) | Hằng ngày 07:00 |
| Publisher | Writer | brief | `drafts` (caption, kịch bản, 3 biến thể hook) | Theo hàng đợi |
| Publisher | Producer | draft | video (onetake pipeline), ảnh, thumbnail | Theo hàng đợi |
| Publisher | Editor/QC | draft + media | `qc_results` pass/fail + lý do | Theo hàng đợi |
| Publisher | Scheduler | draft đã pass | `posts` + comment ghim CTA | Theo khung giờ |
| Publisher | Community | comment mới | trả lời / ẩn / ticket | Mỗi 15 phút |
| MKT | Seeder | bài vừa đăng, review khách thật | comment ghim, tương tác chéo A↔B, bài social proof, inbox, gợi ý share cho nhân viên | Theo trigger sau khi đăng + hằng ngày |
| MKT | Analyst | API insights | `metrics` (24h, 48h, 7 ngày), reward | Hằng ngày 22:00 |
| MKT | Optimizer | metrics, arms | cập nhật bandit, Learnings, prompt version | Hằng ngày 23:00 |
| MKT | Reporter | metrics, events | tin Telegram ngày/tuần | 23:30 / T2 09:00 |

## 7. Các loop (theo anatomy 9 phần của `marketing-loops`)

### L1 — Niche-outlier (Researcher)
- **Cadence:** hằng tuần. **Acts when:** bài trong ngách ≥10× median view của tác giả, hoặc ≥100K view.
- **Body:** thu thập → tính tỉ lệ so với median tác giả → LLM phân tích hook/format/chủ đề/thời điểm → đề xuất arm mới.
- **Không dùng trình duyệt tự động:** mọi hành động seeding đi qua Threads API / Graph API chính thức; không dùng GenLogin hay Agents Local.
- **Phân vai seeding:** S1 và S4 do Page KimQ (acc chính) làm; S2 do nhóm acc hệ sinh thái (`mode = seeder`), mỗi bài chọn ngẫu nhiên 1–3 acc, mỗi acc chỉ comment khi có ý mới, không comment lại bài cũ và không trả lời qua lại giữa các acc seeder; S3 dựa trên review thật đã đồng ý; S5 do nhân viên thật share. Không acc nào đóng vai khách hàng.
- **Self-check:** chỉ lấy cấu trúc, không chép lời/hình/footage.
- **State:** `outliers.source_url` unique; mỗi outlier chuyển thành tối đa 1 arm.
- **Stop:** không có outlier đạt ngưỡng → bỏ qua; nguồn lỗi/bị chặn → dừng nguồn đó, báo.
- **Output:** `outliers`, arm ứng viên trạng thái `candidate`.

### L2 — Daily-creative (Strategist → Writer → Producer → QC → Scheduler)
- **Cadence:** hằng ngày. **Acts when:** hàng chờ đã pass QC của acc < số bài cho phép 2 ngày tới.
- **Body:** Strategist hỏi bandit chọn arm → tạo brief → Writer viết 3 biến thể → Producer render → QC → Scheduler xếp giờ.
- **Self-check:** cổng QC (mục 9).
- **State:** `briefs.id` idempotent; `drafts.content_hash` chống trùng.
- **Stop:** QC fail 3 lần liên tiếp → bỏ brief; kill switch/acc paused → không đăng.
- **Output:** bài đã đăng + comment ghim CTA (link UTM về studio.kimq.tech).

### L3 — Reply-triage (Community)
- **Cadence:** 15 phút. **Acts when:** có comment chưa xử lý trên bài của KimQ.
- **Body:** phân loại {faq, khen, hỏi mua, phàn nàn, toxic/spam, khác} → hành động:
  - faq/khen/hỏi mua: tự trả lời dựa trên FAQ + Claim được phép (hỏi mua kèm link UTM).
  - phàn nàn/đổi trả: trả lời mẫu xin lỗi + mời inbox/hotline, tạo `tickets`, báo Telegram.
  - toxic/spam: ẩn.
  - khác/không chắc (confidence < 0.7): trả lời trung tính an toàn hoặc bỏ qua + log.
- **Self-check:** câu trả lời không chứa claim ngoài danh sách; không trả lời 2 lần một comment.
- **State:** `comments.platform_comment_id` unique, cột `handled_at`.
- **Stop:** vượt giới hạn reply (mục 10) → tạm dừng 1h; lỗi API → backoff.

### L4 — Format-finding / Bandit (Analyst → Optimizer)
- **Cadence:** hằng ngày, chỉ chấm bài ≥48h tuổi. Chi tiết mục 8.
- **Acts when:** có bài mới đủ 48h; arm có đủ dữ liệu để đổi trạng thái.
- **Self-check:** chọn winner theo click về web, không theo view; số liệu thiếu/bất thường → không cập nhật.
- **State:** `arm_stats` (alpha, beta, n), `metrics` khóa theo (post_id, mốc giờ).
- **Stop:** tracking lỗi (0 click toàn bộ > 2 ngày) → không học, báo "dữ liệu nghi lỗi".

### L5 — Weekly review + Learnings (Optimizer, Reporter)
- **Cadence:** hằng tuần, T2. **Acts when:** luôn chạy.
- **Body:** so top/bottom bài theo reward → LLM đề xuất quy luật → chỉ ghi vào Learnings những quy luật có ≥2 bằng chứng độc lập và khác biệt có ý nghĩa (bandit posterior P(tốt hơn) ≥ 0.9) → tạo prompt version mới.
- **Stop:** không có quy luật đạt chuẩn → không ghi; nguồn dữ liệu lỗi → báo "stale data".
- **Output:** Learnings version mới, báo cáo tuần.

### L6 — Seeding minh bạch (Seeder)

Mục tiêu: bài mới có tín hiệu tương tác sớm, có social proof và có người thật nói về sản phẩm. Mọi hành động dùng danh tính thật: acc KimQ, acc founder ghi rõ làm tại KimQ, khách hàng thật, nhân viên thật. Thuần organic, không tốn ngân sách.

| Bước | Mức tự động | Trigger | Hành động |
|---|---|---|---|
| S1 Link CTA | 100% | Ngay sau khi đăng | Threads: acc chính tự reply đầu tiên dưới bài với link UTM về studio.kimq.tech + gợi ý mẫu để thử. Bandit thử thêm arm "link nằm ngay trong bài (`link_attachment`)" để so với link ở reply. Facebook (giai đoạn 2): comment đầu tiên của Page |
| S2 Seeding chéo hệ sinh thái | 80% (20% holdout) | 10–90 phút sau khi đăng, rải ngẫu nhiên | Các acc trong nhóm `seeder` reply dưới danh tính công khai của mình: mẹo dùng, ví dụ prompt, câu hỏi gợi mở, liên hệ với sản phẩm của chính acc đó. Threads: `POST /me/threads` với `reply_to_id` = id bài gốc rồi `threads_publish`. Facebook (giai đoạn 2): Fanpage dùng Graph API (`pages_manage_engagement`). Instagram không tham gia. Lỗi quyền → loại acc khỏi nhóm và báo |
| S3 Social proof thật | 100% | Hằng ngày | Lấy review/feedback của người đã mua thật và đã đồng ý, tạo brief "khách nói gì" cho Strategist; dùng trích dẫn thật khi trả lời comment hỏi chất lượng |
| S4 Kích hoạt người tương tác | 100% | Có reply hỏi giá/cách dùng | Threads: không có API nhắn riêng → acc chính reply công khai kèm link dùng thử (UTM). Facebook (giai đoạn 2): private reply (1 tin/comment) |
| S5 Nhân viên chia sẻ | Bán tự động | Bài thắng theo bandit | Gửi gợi ý nội dung qua Telegram cho nhân viên KimQ share bằng acc thật |

- **Self-check:** comment S2 phải có nội dung mới so với caption, không khen chung chung, không giả vai khách hàng; review S3 phải có `consent = true`.
- **State:** `seeding_actions` khóa theo (post_id, step, account_id) để mỗi bước chạy 1 lần mỗi bài.
- **Stop:** chạm giới hạn ở mục 10 → bỏ qua bước đó; acc paused → bỏ qua; kill switch → dừng.
- **Output:** `seeding_actions`, số bài được nhân viên share trong báo cáo ngày.
- **Đo hiệu quả:** bài có S2 và bài không có S2 (ngẫu nhiên 20%) được so reward để biết tương tác chéo có giúp thật không.

## 8. Machine learning

### 8.1 Reward (mỗi bài, tại mốc 7 ngày; ước lượng sớm tại 48h)

```
reward = 0.5 * z(lead_rate) + 0.3 * z(engagement_rate) + 0.2 * z(retention_or_reach)
lead_rate        = GA4 sessions có utm_content = post_id / reach
engagement_rate  = (comment*2 + share*3 + save*2 + like) / reach
retention_or_reach = avg watch % (video) hoặc reach / follower
z(x) = chuẩn hóa theo median & MAD của 30 bài gần nhất của chính acc đó
win  = reward > 0   (tốt hơn mức thường của acc)
```

### 8.2 Bandit
- **Arm** = tổ hợp {format, kiểu hook, chủ đề}. Giờ đăng là bandit riêng (khung giờ × nền tảng).
- **Lưu ý dữ liệu:** 1 bài/ngày nghĩa là khoảng 30 bài/tháng, nên giữ tối đa 6 arm active cùng lúc và mỗi arm cần ≥3 bài trước khi so; LightGBM (≥300 bài) để sau.
- **Thompson Sampling** Beta-Bernoulli trên `win`; prior Beta(1,1); decay 0.97/ngày để thích nghi xu hướng.
- **Phân bổ:** 80% bài theo bandit, 20% thử arm `candidate` từ L1.
- **Vòng đời arm:** candidate → active (sau 3 bài) → retired (P(win) < 0.2 sau ≥8 bài).
- **Holdout:** 10% bài dùng cấu hình baseline cố định để đo hệ thống có tiến bộ thật.

### 8.3 Chấm điểm biến thể (giai đoạn sau)
- Khi ≥300 bài có reward: train LightGBM (feature: embedding hook/caption bằng `bge-m3`, arm, độ dài, giờ, nền tảng) để chọn 1/3 biến thể của Writer. Trước mốc đó: QC agent chọn biến thể tốt nhất.

### 8.4 Prompt/Playbook version
- Mỗi prompt agent có `prompt_versions`; version mới được A/B như 1 arm, chỉ thay version cũ khi P(tốt hơn) ≥ 0.9.

## 9. Cổng QC (thay người duyệt)

Thứ tự, fail ở bước nào dừng ở đó:
1. **Kiểm tra cứng (code):** từ cấm; độ dài/hashtag theo nền tảng; link phải là link UTM hợp lệ; media đúng tỉ lệ/thời lượng.
2. **Trùng lặp:** độ giống Jaccard trên cụm 3 từ với bài 90 ngày gần nhất < 0.6.
3. **Claim check (LLM, model khác Writer):** mọi khẳng định về sản phẩm phải map được vào "Claim được phép".
4. **Brand & chất lượng (LLM):** chấm 1–10 theo giọng văn, hook, CTA; pass khi ≥7.
5. Fail → Writer viết lại kèm lý do, tối đa 2 lần; vẫn fail → bỏ brief, log.

## 10. Guardrails

| Luật | Ngưỡng mặc định | Gắn với | Hành động |
|---|---|---|---|
| Giới hạn bài/ngày | Giai đoạn đầu: toàn hệ thống 1 bài/ngày, chỉ acc `main` (Threads KimQ) được đăng; acc `seeder` có `posts_per_day = 0`. Tắt tự tăng (`auto_scale: false`), chỉ người duyệt mới bật lại | Scheduler | Không xếp lịch vượt mức; bài xếp cho acc `seeder` bị từ chối |
| Giới hạn reply | ≤30 reply/acc/giờ | Community | Tạm dừng 1h |
| Tự rollback | reward TB 7 ngày giảm >20% so với 7 ngày trước, hoặc comment tiêu cực >15% | Optimizer | Quay về Learnings/prompt version trước, báo |
| Tự dừng acc | Cảnh báo/gỡ bài từ nền tảng, reach giảm >70%, hoặc lỗi API 5 lần liên tiếp | Scheduler, Community | Pause acc 48h, báo Telegram |
| Seeding chéo | ≤3 acc seeder/bài; mỗi acc ≤1 comment/bài và ≤3 comment/ngày; cách nhau ≥10 phút; không acc seeder nào xuất hiện ở >70% số bài trong 14 ngày; comment của các acc seeder trên cùng một bài phải có Jaccard 3-gram <0.5 | Seeder | Bỏ qua acc vi phạm; nếu acc chính bị giảm views >40% so với 14 ngày trước hoặc có cảnh báo từ Meta → tạm dừng S2 toàn bộ 7 ngày và báo |
| Inbox (Facebook, giai đoạn 2) | Chỉ gửi trong khung 24h sau khi người dùng tương tác; ≤1 tin/người/7 ngày | Seeder | Bỏ qua S4 |
| Kill switch | Lệnh `/stop` Telegram hoặc `system_state.kill_switch = true` | Tất cả | Mọi job kiểm tra trước khi chạy, dừng ngay |

Ngưỡng nằm trong `config/guardrails.yaml`, không agent nào được tự sửa.

## 11. Dữ liệu (Postgres 16)

| Bảng | Cột chính |
|---|---|
| `accounts` | id, platform, role(brand/founder), mode(main/seeder/idle), handle, status(active/paused), paused_until, posts_per_day |
| `outliers` | id, platform, source_url (unique), author_median, views, ratio, analysis jsonb, created_at |
| `arms` | id, format, hook_type, topic, status(candidate/active/retired), source_outlier_id |
| `arm_stats` | arm_id, account_id, alpha, beta, n, updated_at |
| `briefs` | id, account_id, arm_id, is_holdout, topic, scheduled_for, status |
| `drafts` | id, brief_id, variant, caption, script, media_path, content_hash, prompt_version_id |
| `qc_results` | draft_id, step, passed, score, reasons jsonb |
| `posts` | id, draft_id, account_id, platform_post_id, utm, promo_code, posted_at |
| `metrics` | post_id, checkpoint(24h/48h/7d), reach, views, watch_pct, likes, comments, shares, saves, clicks, orders, reward |
| `comments` | id, post_id, platform_comment_id (unique), text_hash, category, confidence, action, reply_text, handled_at |
| `tickets` | id, comment_id, type, status |
| `prompt_versions` | id, agent, version, prompt, status, created_at |
| `learnings` | version, rule, evidence jsonb, status, created_at |
| `guardrail_events` | id, rule, account_id, detail jsonb, created_at |
| `seeding_actions` | id, post_id, step(S1–S5), account_id, payload, status, created_at |
| `customer_reviews` | id, source, text, rating, consent, consent_at, used_in_post_id |
| `system_state` | key, value (kill_switch, …) |

PII: không lưu tên/nội dung người comment dạng thô trong log; dùng id nền tảng + hash.

## 12. Công nghệ

- Python 3.12, Postgres 16, Windows Task Scheduler; bí mật để trong `.env` (không commit).
- Ảnh (giai đoạn 1): Producer ghép card 1080×1350 từ ảnh/video thật tạo bằng KimQ Studio (thư mục `assets/showcase/`) + hook màu vàng thương hiệu.
- Video (giai đoạn sau): onetake pipeline (`C:\Users\admin\onetake`) theo skill `video-kimq`.
- Thông báo & kill switch: Telegram bot.
- Tracking: link UTM theo acc/bài (`utm_source`=nền tảng, `utm_medium`=social, `utm_campaign`=acc, `utm_content`=post_id); đọc phiên truy cập bằng GA4 Data API (property của `G-5YDDS9YPER`), cộng link clicks từ insights của nền tảng.
- Skill tham chiếu cài vào `~/.codex/skills`: product-marketing, marketing-loops, social, video, ab-testing, analytics, copywriting.

## 13. Lộ trình

| Tuần | Việc | Tiêu chí xong |
|---|---|---|
| 1 | Brand Brain v1, schema DB, đăng ký Meta app (use case Threads) + nộp audit TikTok, Telegram bot + kill switch, QC gate | QC chạy được trên draft mẫu |
| 2 | L2 + L3 tự động: acc Threads KimQ đăng 1 bài/ngày, nhóm acc Threads hệ sinh thái seeding (S1–S2) | Đăng đều 7 ngày không lỗi, reply tự động |
| 3 | Analyst + reward + L4 bandit; L6 bước S1–S4 | Bandit cập nhật hằng ngày, seeding tự chạy sau mỗi bài |
| 4 | L1 research + L5 learnings + rollback | Learnings v2 được ghi tự động |
| 5+ | L6 bước S5 (nhân viên share); Facebook Page + Fanpage seeding, Instagram; TikTok (sau audit), YouTube/X; LightGBM khi ≥300 bài | |

## 14. Quyết định đã chốt

| Câu hỏi | Quyết định |
|---|---|
| Sản phẩm | KimQ Studio — https://studio.kimq.tech/ |
| Đo kết quả | Click/phiên truy cập về web qua UTM + GA4 |
| Acc B (founder) | Đã có Facebook Page và Instagram |
| Nhóm seeder hệ sinh thái | Giai đoạn 1: các acc Threads thật trong hệ sinh thái, bio công khai danh tính. Mỗi acc đăng nhập Meta app 1 lần (acc phải được thêm làm Threads Tester khi app chưa qua App Review). Ngày đầu chạy thử 1 reply/acc; acc nào API báo lỗi quyền thì loại khỏi nhóm. Giai đoạn 2: Fanpage (không cần chung Business Manager) |
| LLM | CLIProxyAPI theo config Codex trên máy |
| Review khách | Đã có danh sách khách đồng ý, dùng cho L6 S3 |
| Ngân sách | Giai đoạn này thuần organic, chưa KOC, chưa boost |

Việc cần chuẩn bị trước khi code: quyền đọc GA4 Data API (service account), Meta app có use case Threads + danh sách acc Threads (acc chính + seeder) được thêm làm Threads Tester, Telegram bot token.


## Update 2026-11-13: Publishing without a Meta app

- Owner has no Facebook account, so no Meta developer app. Decision (option 3): the main account @kimqtech also publishes through GenLogin profile 25889661 driving threads.com with Playwright (`kimq/threads_web.py`).
- Seeder @mewfukdoing (profile 26586504) replies through the same module (`reply`).
- Default is dry-run; `--live` is required to actually post. Hard cap 1 post/day stays enforced by the Scheduler before calling `publish`.
- Analyst reads views/replies from the web profile and Insights page (scrape), clicks from GA4 UTM.
- Risk: UI selectors can change and browser automation is outside Meta's API terms. Mitigation: selector smoke test daily (dry-run), stop the account on any checkpoint/warning, human-like delays. `kimq/threads_auth.py` remains as the path to switch back to the official API if a Meta app becomes available.


## Update 2026-11-13: Content Publisher team implemented

- Storage: SQLite `data/kimq.db` instead of Postgres for phase 1 (1 post/day, single machine, no DB credentials needed). Schema mirrors section 11 subset; can move to Postgres later.
- Content source: templates from studio.kimq.tech sitemap (~3,000 `/mau/...` pages, JSON-LD gives title, description, prompt, image). Each post showcases one unused image template; first reply links to that template page with UTM (utm_content = post_key).
- Pipeline `python -m kimq daily --live`: guards (kill switch, cap 1/day, account paused) → pick template (avoid last 3 categories) → Writer (Claude, 3 variants, XML tags) → hard QC + dup check → LLM QC (Gemini, claims + score ≥7) → rewrite up to 2× → Producer card 1080×1350 → publish via GenLogin → S1 reply with link → schedule S2.
- Seeder `python -m kimq seed` every 10 min: runs due S2 actions with all section-10 limits; replies are tips/variations/questions from the seeder's real persona, never fake customer experience.
- Community `python -m kimq community` every 30 min: reads replies on posts ≤7 days, skips ecosystem accounts, triage (Haiku) → reply (Claude) with FAQ/claims; complaints and spam are reported (hiding is manual for now).
- Kill switch: `python -m kimq stop|start`, or Telegram /stop /start /status once TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID are set.
- Scheduling: `scripts/register_tasks.ps1` (Task Scheduler folder \KimQ\): daily-post 19:30, seed 10 min, community 30 min, telegram 2 min.
- Not yet (MKT team next): Researcher L1, Analyst/GA4 + Insights, bandit Optimizer, Learnings, Reporter.


## Update 2026-11-13: MKT team implemented

- Analyst `python -m kimq analyst` (every 3h): metrics checkpoints 24h/48h/7d per post, views + likes + reposts scraped from threads.com, `external_replies` excludes ecosystem accounts. Reward = robust z-score vs history (needs >=3 posts). GA4 clicks deferred (`clicks_for()` returns None) until the service account JSON is provided; reward currently uses engagement + views only.
- Bandit (`kimq/bandit.py`): Thompson sampling over hook arms, decay 0.97, 10% holdout on baseline `ket_qua`, 20% traffic to candidate arms, promote after 3 wins, retire if P(win) < 0.2 after >=8 trials (baseline never retired).
- Optimizer `python -m kimq optimize` (daily 21:00): feeds 48h rewards to bandit; auto-rollback Learnings if 7-day engagement drops >20%; pauses S2 seeding 7 days if views drop >40%; writes weekly Learnings via LLM once >=6 posts exist.
- Learnings (`kimq/learnings.py`): versioned rules written into section 7 of `product-marketing.md` (Brand Brain), every version restorable.
- Researcher `python -m kimq research` (daily 06:00): Threads search via seeder profile over `config/research.yaml` queries, outlier = likes >=500 or reposts+shares >=200 within 45 days; LLM proposes up to 2 new candidate hook arms (max 4 candidates). First live run: 5 outliers, 2 new arms.
- Reporter `python -m kimq report` (daily 22:00): posts, seeding, community, bandit leaderboard, kill switch status (Telegram when configured).
- Pending from owner: GA4 service account, Telegram bot token/chat id, separate proxies per GenLogin profile.

## Update 2026-11-17: Research v2 (cost-optimized, self-learning)

- Sources table `research_sources` (keyword | creator) with status active/cooldown/retired. Daily pick = Thompson sampling on Beta(1+outliers+2*wins, 1+misses): 4 keywords + 10 creators/day, monthly fetch budget (`monthly_post_budget`).
- T1 collect (code, free): search + creator profile pages via GenLogin reader (`reader_profile` in `config/research.yaml`, defaults to seeder). Every post stored in `creator_posts` for per-creator baselines.
- T2 filter (code, free): outlier = likes >= 5x creator median (>=8 known posts, >=50 likes, <=30 days) with absolute fallback (>=500 likes or >=200 reposts+shares) for unknown creators; niche filter for creator pages. Vietnamese authors of keyword outliers are auto-added as creators (max 40).
- T3 tag (`tagger` role, cheap Flash model, 15/day): hook_type, format, topic, cta, length, emotion, one-line formula.
- T4 synthesize (`research` role, every 7 days): tag stats + top formulas + bandit leaderboard -> <=2 candidate hook arms, 3-5 weekly topics (`research_ideas`), <=3 new keywords, <=5 creators.
- Learning loop: wins credited to sources whose outliers inspired arms that became active; sources with no outlier for 14 days -> cooldown (scanned weekly), 28 days -> retired (min 4 keywords kept).
- Writer gets top 3 recent formulas as structural inspiration.
- CLI: `research [--synth] [--discover N]`, `sources`. `--discover 30` bootstraps the watchlist (`config/watchlist.yaml`).
- Apify actor as alternative reader: pending owner's API token.
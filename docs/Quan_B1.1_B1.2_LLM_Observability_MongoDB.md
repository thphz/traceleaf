# B1.1–B1.2 — Nghiên cứu nền tảng và Data Dictionary
**Dự án:** LLM Observability với MongoDB  
**Người phụ trách:** Quân  
**Thời gian:** 08–12/10/2026  
**Trạng thái:** Bản nghiên cứu ban đầu — cần đối chiếu với phiên bản thư viện và yêu cầu cụ thể của nhóm.

---

## Mục lục

1. Mục tiêu
2. B1.1 — Nghiên cứu đặc tả
   - OpenTelemetry GenAI Semantic Conventions
   - OpenInference
   - Bảng so sánh OpenTelemetry GenAI và OpenInference
   - Bảng so sánh MongoDB Document Collection và Time Series Collection
   - Bảo mật và sanitization
3. B1.2 — Data Dictionary
   - Chiều 1 — Ngữ nghĩa
   - Chiều 2 — Kinh tế và độ trễ
   - Chiều 3 — Công cụ
   - Chiều 4 — Đánh giá
4. Ví dụ document JSON
5. Các quyết định cần thống nhất với nhóm
6. Kế hoạch thực hiện
7. Tài liệu tham khảo

---

## 1. Mục tiêu

1. Tìm hiểu các chuẩn/đặc tả hỗ trợ quan sát hoạt động của ứng dụng LLM.
2. So sánh vai trò của OpenTelemetry GenAI Semantic Conventions và OpenInference.
3. Đề xuất cách lưu trữ dữ liệu quan sát trên MongoDB.
4. Xây dựng Data Dictionary theo 4 chiều: ngữ nghĩa; kinh tế và độ trễ; công cụ; đánh giá.
5. Đề xuất nguyên tắc bảo vệ dữ liệu nhạy cảm trước khi ghi log.

## 2. B1.1 — Nghiên cứu đặc tả

### 2.1. LLM Observability là gì?

LLM Observability (khả năng quan sát hệ thống LLM) là việc thu thập và phân tích dữ liệu vận hành để hiểu một yêu cầu được xử lý như thế nào, model nào được gọi, sử dụng bao nhiêu token, mất bao lâu, công cụ nào được dùng và có lỗi hay vấn đề chất lượng nào xảy ra hay không.

Các dữ liệu thường được theo dõi:
- **Trace:** toàn bộ hành trình xử lý của một yêu cầu.
- **Span:** một bước cụ thể trong trace, ví dụ gọi LLM hoặc gọi công cụ.
- **Attributes:** các thuộc tính mô tả span, chẳng hạn tên model, loại thao tác, số token hoặc trạng thái lỗi.
- **Metrics:** số liệu tổng hợp như độ trễ, tỷ lệ lỗi và lượng token.
- **Logs/Events:** thông tin sự kiện hoặc lỗi phát sinh trong quá trình xử lý.

Một trace có thể gồm nhiều span lồng nhau. Ví dụ: `CHAIN` → `RETRIEVER` → `LLM` → `TOOL` → `LLM`.

### 2.2. OpenTelemetry GenAI Semantic Conventions

OpenTelemetry (OTel) cung cấp các quy ước ngữ nghĩa để các hệ thống ghi nhận telemetry theo cách nhất quán. Nhóm quy ước GenAI mô tả các thuộc tính có thể dùng khi theo dõi thao tác của ứng dụng AI tạo sinh.

Một số trường/nhóm thuộc tính cần khảo sát:
- `gen_ai.operation.name`: loại thao tác GenAI.
- `gen_ai.request.model`: model được yêu cầu.
- `gen_ai.response.model`: model thực tế trả lời, nếu có.
- `gen_ai.usage.input_tokens`: số token đầu vào, nếu được cung cấp.
- `gen_ai.usage.output_tokens`: số token đầu ra, nếu được cung cấp.
- `gen_ai.tool.name`: tên công cụ, khi có thao tác gọi tool.

**Lưu ý:** tên thuộc tính và trạng thái ổn định có thể thay đổi theo phiên bản đặc tả. Khi triển khai, cần kiểm tra tài liệu chính thức và phiên bản instrumentation đang sử dụng; không tự giả định mọi thuộc tính đều bắt buộc hoặc được mọi nhà cung cấp hỗ trợ.

### 2.3. OpenInference

OpenInference là bộ quy ước và công cụ hướng tới việc instrument, biểu diễn và quan sát ứng dụng AI/LLM. Nó sử dụng mô hình trace/span và cung cấp các quy ước để phân loại những bước trong quy trình AI.

Các loại span được nhắc đến trong kế hoạch:
- `LLM`: gọi mô hình ngôn ngữ.
- `AGENT`: bước điều phối/lập kế hoạch của agent.
- `TOOL`: gọi một công cụ.
- `CHAIN`: chuỗi hoặc quy trình kết hợp nhiều bước.
- `RETRIEVER`: truy xuất tài liệu/dữ liệu.
- `EMBEDDING`: tạo vector embedding.

Ví dụ một luồng RAG có thể gồm `CHAIN` → `RETRIEVER` → `LLM`. Một agent có thể gọi `TOOL` rồi tiếp tục gọi `LLM`. Cấu trúc thực tế phụ thuộc framework và cách instrument.

### 2.4. Bảng so sánh: OpenTelemetry GenAI và OpenInference



Hai công nghệ này có liên quan nhưng **không hoàn toàn giống nhau**. Bảng dưới đây so sánh theo mục đích, dữ liệu và cách sử dụng trong dự án.

| Tiêu chí | OpenTelemetry GenAI Semantic Conventions | OpenInference |
|---|---|---|
| Mục đích chính | Chuẩn hóa tên và ý nghĩa thuộc tính telemetry cho các thao tác GenAI | Hỗ trợ instrument và quan sát các bước trong ứng dụng AI/LLM |
| Trọng tâm | Quy ước thuộc tính như thao tác, model, token và thông tin liên quan | Mô tả loại span/bước xử lý như LLM, AGENT, TOOL, CHAIN, RETRIEVER, EMBEDDING |
| Mô hình quan sát | Tích hợp với mô hình telemetry của OpenTelemetry: trace, span, metrics, logs | Dùng trace/span và các thuộc tính phục vụ quan sát ứng dụng AI |
| Ví dụ thông tin | Tên thao tác, model yêu cầu/đáp ứng, số token nếu được cung cấp | Loại span, thông tin đầu vào/đầu ra và thuộc tính liên quan đến bước AI |
| Phạm vi sử dụng | Có thể dùng làm quy ước chung để các hệ thống ghi telemetry nhất quán | Hữu ích khi cần biểu diễn chi tiết các bước đặc thù trong quy trình AI |
| Điểm mạnh | Hòa nhập với hệ sinh thái OpenTelemetry và các công cụ telemetry | Có cách phân loại tập trung vào các hoạt động AI/LLM |
| Điểm cần lưu ý | Phải kiểm tra phiên bản quy ước và thuộc tính nào đang ổn định | Cần kiểm tra phiên bản thư viện và khả năng tích hợp với framework đang dùng |
| Vai trò trong dự án | Tham khảo để chuẩn hóa các trường telemetry chung | Tham khảo để phân loại các span AI và ánh xạ dữ liệu |
| Có phải cơ sở dữ liệu không? | Không | Không |
| Quan hệ với MongoDB | Cung cấp quy ước cho dữ liệu được thu thập; MongoDB có thể lưu dữ liệu đó | Cung cấp quy ước/khả năng instrument; MongoDB có thể lưu dữ liệu đó |

**Kết luận:** Có thể dùng hai bộ quy ước bổ trợ nhau, nhưng nhóm cần chọn schema nội bộ thống nhất và ghi rõ nguồn/phiên bản của từng trường. Không nên giả định mọi thuộc tính đều có mặt trong mọi framework hoặc nhà cung cấp.

### 2.5. Bảng so sánh: MongoDB Document Collection và Time Series Collection

| Tiêu chí | Document Collection | Time Series Collection |
|---|---|---|
| Cách tổ chức | Lưu các tài liệu BSON linh hoạt | Tổ chức dữ liệu theo thời gian, thường gồm thời điểm và metadata |
| Phù hợp với | Trace/span chi tiết, cấu hình, kết quả đánh giá và dữ liệu lồng nhau | Metrics hoặc sự kiện có timestamp, cần phân tích theo thời gian |
| Cấu trúc dữ liệu | Linh hoạt, các document có thể có trường khác nhau | Cần thiết kế rõ trường thời gian và metadata |
| Truy vấn điển hình | Tìm theo trace_id, span_id, loại span, trạng thái hoặc model | Tổng hợp số liệu theo khoảng thời gian, ví dụ độ trễ theo phút/giờ |
| Ưu điểm | Dễ lưu payload có cấu trúc khác nhau giữa LLM, TOOL, RETRIEVER | Được tối ưu cho kiểu dữ liệu chuỗi thời gian |
| Điều cần cân nhắc | Thiết kế index, dung lượng, retention và cách truy vấn | Có các quy tắc/giới hạn riêng; cần kiểm tra phiên bản MongoDB và nhu cầu cập nhật/xóa |
| Ví dụ trong dự án | Một document chứa trace/span và metadata của lần gọi LLM | Một bản ghi đo latency hoặc token tại một thời điểm |
| Đề xuất ban đầu | Dùng cho trace/span chi tiết | Chỉ cân nhắc cho metrics theo thời gian nếu workload phù hợp |

**Kết luận:** Với bản đầu của dự án, Document Collection là lựa chọn dễ bắt đầu cho trace/span có cấu trúc linh hoạt. Time Series Collection có thể phù hợp với metrics theo thời gian. Đây là đề xuất ban đầu, cần xác nhận dựa trên truy vấn, dung lượng và phiên bản MongoDB mà nhóm triển khai.

### 2.6. Nguyên tắc bảo mật và sanitization

Không nên ghi trực tiếp dữ liệu nhạy cảm vào trace hoặc log. Trước khi lưu:
1. Xác định các trường có thể chứa thông tin cá nhân (PII), dữ liệu sức khỏe (PHI), thông tin xác thực hoặc nội dung bí mật.
2. Loại bỏ hoặc che/mã hóa các giá trị không cần thiết; ưu tiên lưu metadata thay vì toàn bộ nội dung prompt/response.
3. Không lưu API key, mật khẩu, access token hoặc thông tin xác thực trong tham số tool.
4. Giới hạn quyền đọc dữ liệu; dùng biến môi trường/secret manager cho thông tin kết nối.
5. Đặt chính sách thời hạn lưu trữ và xóa dữ liệu phù hợp.
6. Ghi rõ trường nào được phép lưu nội dung thô, trường nào phải sanitize, và cách kiểm thử quy tắc đó.

---

## 3. B1.2 — Data Dictionary

Data Dictionary là danh mục định nghĩa các trường dữ liệu chuẩn mà hệ thống sẽ thu thập. Bảng dưới đây là **đề xuất ban đầu**; nhóm cần xác nhận schema cuối cùng dựa trên framework, phiên bản đặc tả và yêu cầu sản phẩm.

Quy ước:
- `string`: chuỗi ký tự.
- `number`: số.
- `boolean`: đúng/sai.
- `object`: đối tượng JSON/BSON.
- `array`: danh sách.
- `datetime`: thời điểm.
- `nullable`: có thể không có giá trị.

### 3.1. Bảng Data Dictionary — Chiều 1: Ngữ nghĩa

| Tên trường đề xuất | Kiểu | Ý nghĩa | Ví dụ | Bảo mật/Ghi chú |
|---|---|---|---|---|
| `trace_id` | string | Định danh toàn bộ luồng xử lý | `"tr_001"` | Không chứa thông tin cá nhân |
| `span_id` | string | Định danh một bước xử lý | `"sp_003"` | Dùng để truy vết |
| `parent_span_id` | string/null | Span cha | `"sp_001"` | Null với span gốc |
| `span_kind` | string | Loại bước theo quy ước được chọn | `"LLM"` | Chuẩn hóa enum |
| `messages` | array | Danh sách message theo vai trò | `[{ "role": "user", "content": "[REDACTED]" }]` | Nội dung phải được sanitize; tránh lưu raw mặc định |
| `model_config.request_model` | string | Model yêu cầu | `"model-name"` | Không lưu secret |
| `model_config.response_model` | string/null | Model thực tế trả lời | `"model-name"` | Có thể khác model yêu cầu |
| `model_config.temperature` | number/null | Tham số nhiệt độ | `0.2` | Ghi nhận nếu có |
| `model_config.top_p` | number/null | Tham số top-p | `0.9` | Ghi nhận nếu có |
| `model_config.top_k` | number/null | Tham số top-k | `40` | Chỉ ghi khi model hỗ trợ |
| `model_config.seed` | number/null | Seed nếu được hỗ trợ | `42` | Không phải API nào cũng hỗ trợ |
| `start_time` | datetime | Thời điểm bắt đầu span | `2026-10-10T10:00:00Z` | Dùng định dạng thời gian thống nhất |
| `end_time` | datetime/null | Thời điểm kết thúc span | `2026-10-10T10:00:01Z` | Có thể null khi đang chạy |
| `status` | string | Trạng thái thực thi | `"OK"` | Chuẩn hóa giá trị |
| `privacy.sanitized` | boolean | Cho biết dữ liệu đã qua bước sanitize | `true` | Cần được kiểm tra bằng pipeline |

### 3.2. Bảng Data Dictionary — Chiều 2: Kinh tế và độ trễ

| Tên trường đề xuất | Kiểu | Ý nghĩa | Ví dụ | Bảo mật/Ghi chú |
|---|---|---|---|---|
| `input_tokens` | number/null | Số token đầu vào | `120` | Theo usage do nhà cung cấp trả về |
| `cache_read_tokens` | number/null | Token đọc từ cache | `20` | Chỉ có nếu nhà cung cấp cung cấp |
| `cache_write_tokens` | number/null | Token ghi vào cache | `0` | Chỉ có nếu nhà cung cấp cung cấp |
| `output_tokens` | number/null | Số token đầu ra | `80` | Theo usage do nhà cung cấp trả về |
| `reasoning_tokens` | number/null | Token suy luận nếu có | `15` | Không phải model nào cũng báo |
| `ttft_ms` | number/null | Thời gian đến token đầu tiên (ms) | `350` | Phù hợp với phản hồi streaming |
| `total_ms` | number/null | Tổng thời gian xử lý (ms) | `1200` | Quy định rõ điểm bắt đầu/kết thúc |
| `duration_ms` | number/null | Thời lượng của span (ms) | `850` | Tránh nhầm với thời lượng toàn request |
| `latency_percentile` | object/null | Các phân vị độ trễ tổng hợp | `{ "p50": 300, "p95": 900, "p99": 1400 }` | Thường tính trên tập dữ liệu, không phải một request |
| `estimated_cost` | number/null | Chi phí ước tính | `0.0012` | Cần bảng giá, đơn vị tiền và thời điểm áp dụng |
| `cost_currency` | string/null | Đơn vị tiền tệ | `"USD"` | Chỉ có ý nghĩa khi tính chi phí |

**Lưu ý về P50/P95/P99:** đây là thống kê tổng hợp trên nhiều lượt chạy trong một khoảng thời gian/nhóm truy vấn, không nên gán trực tiếp như thuộc tính gốc của từng span riêng lẻ.

### 3.3. Bảng Data Dictionary — Chiều 3: Công cụ

| Tên trường đề xuất | Kiểu | Ý nghĩa | Ví dụ | Bảo mật/Ghi chú |
|---|---|---|---|---|
| `tool_call_id` | string/null | Định danh lần gọi công cụ | `"tc_001"` | Dùng để liên kết request và response |
| `tool_name` | string/null | Tên công cụ | `"search_docs"` | Chuẩn hóa tên |
| `tool_arguments` | object/null | Tham số đầu vào của tool | `{ "query": "[REDACTED]" }` | Phải loại bỏ secret/PII |
| `tool_result` | object/string/null | Kết quả trả về | `{ "count": 3 }` | Có thể chứa dữ liệu nhạy cảm |
| `tool_status` | string/null | Trạng thái gọi tool | `"SUCCESS"` | Chuẩn hóa enum |
| `error.type` | string/null | Loại lỗi | `"TimeoutError"` | Không ghi secret trong thông báo lỗi |
| `error.message` | string/null | Mô tả lỗi đã làm sạch | `"Tool timed out"` | Xóa token, nội dung riêng tư và dữ liệu nhạy cảm |
| `tool_duration_ms` | number/null | Thời gian thực thi tool | `240` | Đơn vị milliseconds |

### 3.4. Bảng Data Dictionary — Chiều 4: Đánh giá

| Tên trường đề xuất | Kiểu | Ý nghĩa | Ví dụ | Bảo mật/Ghi chú |
|---|---|---|---|---|
| `hallucination_flag` | boolean/null | Đánh dấu có/không phát hiện hallucination | `false` | Cần định nghĩa tiêu chí và nguồn đánh giá |
| `faithfulness_score` | number/null | Mức độ câu trả lời bám sát nguồn/ngữ cảnh | `0.92` | Quy ước thang điểm 0–1 |
| `relevance_score` | number/null | Mức độ liên quan với câu hỏi | `0.88` | Quy ước thang điểm 0–1 |
| `context_precision` | number/null | Độ chính xác của ngữ cảnh được truy xuất theo evaluator | `0.85` | Xác định rõ bộ đánh giá |
| `evaluations.status` | string | Trạng thái đánh giá | `"completed"` | Ví dụ: `pending`, `completed`, `failed` |
| `evaluations.evaluator` | string/null | Tên evaluator hoặc phương pháp | `"ragas"` | Ghi phiên bản nếu cần tái lập |
| `evaluations.created_at` | datetime/null | Thời điểm đánh giá | `2026-10-10T10:00:02Z` | Dùng UTC thống nhất |
| `evaluations.reason` | string/null | Giải thích kết quả đánh giá | `"Answer supported by context"` | Tránh đưa dữ liệu nhạy cảm vào giải thích |

**Lưu ý:** các điểm đánh giá không tự sinh ra chỉ bằng cách thu thập trace. Nhóm cần chọn evaluator, xác định dữ liệu tham chiếu và quy tắc tính điểm trước khi dùng trong báo cáo.

### 3.5. Trường quản trị nên có

| Tên trường | Kiểu | Ý nghĩa |
|---|---|---|
| `schema_version` | string | Phiên bản schema nội bộ |
| `source_convention` | string | Nguồn quy ước, ví dụ OTel hoặc OpenInference |
| `instrumentation_version` | string/null | Phiên bản thư viện instrument |
| `service_name` | string | Tên dịch vụ phát sinh telemetry |
| `environment` | string | Môi trường `development`, `staging` hoặc `production` |
| `created_at` | datetime | Thời điểm ghi dữ liệu |
| `retention_until` | datetime/null | Thời điểm hết hạn lưu nếu áp dụng TTL |

---

## 4. Ví dụ document minh họa

Ví dụ dưới đây chỉ để minh họa cấu trúc nội bộ; không khẳng định là schema chính thức của OTel/OpenInference.

```json
{
  "schema_version": "0.1",
  "trace_id": "tr_001",
  "span_id": "sp_002",
  "parent_span_id": "sp_001",
  "span_kind": "LLM",
  "service_name": "llm-observability-demo",
  "environment": "development",
  "start_time": "2026-10-10T10:00:00Z",
  "end_time": "2026-10-10T10:00:01Z",
  "status": "OK",
  "model_config": {
    "request_model": "model-name",
    "response_model": "model-name",
    "temperature": 0.2
  },
  "usage": {
    "input_tokens": 120,
    "output_tokens": 80
  },
  "duration_ms": 1000,
  "privacy": {
    "sanitized": true
  },
  "source_convention": "internal-normalized-schema"
}
```

---

## 5. Các quyết định cần thống nhất với nhóm

- [ ] Chọn phiên bản OpenTelemetry GenAI Semantic Conventions và OpenInference sẽ tham chiếu.
- [ ] Xác định schema nội bộ dùng chung hay lưu nguyên bản theo từng nguồn rồi ánh xạ.
- [ ] Quyết định có lưu nội dung `messages`, `tool_arguments`, `tool_result` hay chỉ lưu metadata đã làm sạch.
- [ ] Chọn Document Collection, Time Series Collection hoặc kết hợp; căn cứ vào truy vấn và dung lượng thực tế.
- [ ] Xác định retention, index, phân quyền và quy trình xóa dữ liệu.
- [ ] Chọn evaluator và cách tính `hallucination_flag`, faithfulness, relevance, context precision.
- [ ] Thống nhất tên trường, kiểu dữ liệu, đơn vị đo và quy tắc xử lý trường thiếu.

## 6. Kế hoạch thực hiện và tiêu chí hoàn thành

### B1.1 — Nghiên cứu đặc tả
- [ ] Đọc tài liệu chính thức OpenTelemetry GenAI.
- [ ] Đọc tài liệu/repository chính thức OpenInference.
- [ ] Đọc tài liệu MongoDB về Document và Time Series Collections.
- [ ] Hoàn thiện bảng so sánh và ghi nguồn tham khảo.
- [ ] Trao đổi với nhóm để chốt cách ánh xạ dữ liệu.

### B1.2 — Data Dictionary
- [ ] Rà soát đủ 4 chiều dữ liệu.
- [ ] Mỗi trường có tên, kiểu, ý nghĩa, ví dụ và ghi chú bảo mật.
- [ ] Phân biệt trường bắt buộc, tùy chọn và chỉ có khi nhà cung cấp hỗ trợ.
- [ ] Kiểm tra đơn vị thời gian, token, tiền tệ và thang điểm.
- [ ] Chốt phiên bản đầu tiên của schema với nhóm.

## 7. Tài liệu tham khảo

1. OpenTelemetry — GenAI semantic conventions: https://opentelemetry.io/docs/specs/semconv/gen-ai/
2. OpenTelemetry Semantic Conventions repository: https://github.com/open-telemetry/semantic-conventions
3. OpenInference repository: https://github.com/Arize-ai/openinference
4. MongoDB — Time Series Collections: https://www.mongodb.com/docs/manual/core/timeseries-collections/
5. MongoDB — BSON Documents: https://www.mongodb.com/docs/manual/core/document/


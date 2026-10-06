# **Nghiên cứu Kiến trúc Nền tảng LLM Observability và Quản trị Chi phí Dựa trên MongoDB**

## **Tổng quan và Kiến trúc Kỹ thuật LLM Observability**

Sự bùng nổ của các mô hình ngôn ngữ lớn (LLM) và hệ thống tác nhân thông minh (agentic AI) đã làm thay đổi căn bản mô hình giám sát hệ thống phần mềm1. Các nền tảng giám sát hiệu năng ứng dụng truyền thống (Application Performance Monitoring \- APM) vốn được tối ưu hóa cho các hệ thống tất định (deterministic systems), nơi các chỉ số cốt lõi xoay quanh mức độ sử dụng tài nguyên phần cứng, thông lượng mạng, tỷ lệ lỗi HTTP và thời gian đáp ứng của dịch vụ3. Tuy nhiên, các hệ thống ứng dụng LLM vận hành theo cơ chế phi tất định1. Một lượt gọi API tới LLM có thể trả về mã phản hồi HTTP 200 OK với độ trễ danh định, nhưng nội dung sinh ra lại chứa thông tin ảo giác sai lệch hoàn toàn so với tài liệu ngữ cảnh, vi phạm chính sách bảo mật hoặc khiến tác nhân rơi vào các chu kỳ lặp bất tận làm cạn kiệt ngân sách vận hành1.  
Khái niệm LLM Observability ra đời nhằm lấp đầy khoảng trống này bằng cách mở rộng mô hình viễn trắc từ tầng hạ tầng sang tầng ngữ nghĩa và kinh tế học xử lý dữ liệu1. Nền tảng quan sát LLM tích hợp khả năng truy vết phân tán (distributed tracing) để theo dõi toàn bộ đường đi suy luận của mô hình, bóc tách cấu trúc ngữ cảnh và đánh giá chất lượng đầu ra một cách liên tục6.  
Cấu trúc cốt lõi của một hệ thống truy vết LLM hiện đại dựa trên mô hình Cây Thực thi (Trace-Span Tree)1. Một Trace đại diện cho toàn bộ hành trình xử lý một yêu cầu độc lập của người dùng hoặc một phiên làm việc hoàn chỉnh7. Bên trong mỗi Trace, các đơn vị công việc riêng biệt được chia nhỏ thành các Span có quan hệ cha-con phân cấp1. Một lượt tương tác phức tạp có thể khởi đầu bằng một Span gốc đại diện cho tác nhân điều phối (invoke\_agent), tiếp nối bởi các Span con phụ trách từng lượt gọi mô hình suy luận (chat), các Span truy xuất dữ liệu từ cơ sở dữ liệu véc-tơ (retrieval) và các Span thực thi công cụ bên ngoài (execute\_tool)1. Việc định danh và liên kết phân cấp này được duy trì nhất quán thông qua các mã nhận diện ngữ cảnh lan truyền gồm trace\_id, span\_id và parent\_span\_id7.  
Hiện nay, hai đặc tả dữ liệu viễn trắc đang định hình kiến trúc giám sát LLM trong ngành là OpenTelemetry (OTel) Semantic Conventions for GenAI và OpenInference1:  
OpenTelemetry GenAI Semantic Conventions là nỗ lực chuẩn hóa do Cloud Native Computing Foundation (CNCF) thúc đẩy nhằm hợp nhất toàn bộ dữ liệu viễn trắc AI vào không gian tên gen\_ai.\*3. OTel phân loại hành vi thông qua các thuộc tính chuẩn hóa như gen\_ai.operation.name (chẳng hạn như chat, text\_completion, embeddings, execute\_tool, invoke\_agent), kết hợp cùng các thông số chi tiết về hạ tầng cung cấp (gen\_ai.provider.name), định danh phiên hội thoại (gen\_ai.conversation.id) và khối lượng token chi tiết (gen\_ai.usage.\*)8. Chuẩn OTel hướng tới khả năng tương thích trực tiếp với hạ tầng viễn trắc hiện hữu trong doanh nghiệp, cho phép dữ liệu LLM chảy thẳng vào các hệ thống APM mở rộng mà không cần phân tách lớp thu thập3.  
Ngược lại, OpenInference là bộ quy chuẩn mã nguồn mở do cộng đồng Arize AI khởi xướng, tập trung chuyên biệt vào việc gỡ lỗi và trực quan hóa các chuỗi suy luận AI11. Thay vì dựa trên các tên thao tác tổng quát, OpenInference thiết lập một hệ thống phân loại kiểu Span cụ thể (openinference.span.kind) bao gồm các định danh như LLM, AGENT, TOOL, CHAIN, RETRIEVER, và EMBEDDING13. Cách tiếp cận này giúp việc biểu diễn đồ thị thực thi của các khung phát triển như LangChain hay LlamaIndex trở nên trực quan và tương thích sâu với các giao diện gỡ lỗi chuyên biệt13.

| Tiêu chí So sánh | OpenTelemetry GenAI Semantic Conventions | OpenInference Specification |
| :---- | :---- | :---- |
| **Cơ quan chủ quản** | Cloud Native Computing Foundation (CNCF)3 | Arize AI và Cộng đồng Mã nguồn mở11 |
| **Phạm vi tương thích** | Đồng bộ toàn diện với hạ tầng APM doanh nghiệp (Datadog, Dynatrace, New Relic)3 | Tối ưu hóa sâu cho công cụ LLM Tracing và Debugging UI (Arize Phoenix, Laminar)11 |
| **Phân loại Span** | Phân cấp qua gen\_ai.operation.name và các OTel Span Kind chuẩn (CLIENT, INTERNAL)8 | Định nghĩa thuộc tính riêng openinference.span.kind (LLM, TOOL, CHAIN, v.v.)13 |
| **Mức độ hoàn thiện** | Đang phát triển (Development status) tại kho lưu trữ riêng biệt3 | Được ứng dụng thực tế rộng rãi thông qua bộ thư viện OpenLLMetry11 |
| **Thuộc tính Đánh giá** | Tích hợp qua hệ sinh thái OTel Events hoặc Span Events mở rộng18 | Cung cấp cấu trúc thuộc tính định lượng và phản hồi trực tiếp trên Span13 |

Việc chuẩn hóa này triệt tiêu tình trạng phụ thuộc công nghệ (vendor lock-in), cho phép các tổ chức xây dựng tầng thu thập viễn trắc một lần và định tuyến dữ liệu linh hoạt tới các hệ thống lưu trữ phân tích chuyên dụng3.

## **Phân tích Thành phần Dữ liệu Toàn diện trong Vòng đời Lượt gọi LLM**

Để quản trị toàn diện một hệ thống AI, nền tảng giám sát phải thu thập và cấu trúc hóa đầy đủ bốn chiều thông tin viễn trắc xuyên suốt vòng đời của từng lượt gọi suy luận.

### **Nội dung Prompt, Completion và Cấu hình Mô hình**

Dữ liệu trao đổi ngữ nghĩa là cơ sở thiết yếu để kiểm tra chất lượng hồi đáp, phân tích lỗi logic và huấn luyện mô hình sau này2. Nền tảng cần lưu trữ mảng cấu trúc tin nhắn (messages) theo đúng vai trò phân cấp bao gồm system (chỉ thị hệ thống), user (yêu cầu người dùng), assistant (nội dung phản hồi của mô hình), và tool (dữ liệu trả về từ các công cụ ngoại vi)8.  
Bên cạnh văn bản thuần túy, các siêu dữ liệu cấu hình suy luận ảnh hưởng trực tiếp đến tính ổn định của câu trả lời20. Nền tảng phải ghi nhận chính xác tên mô hình được gửi đi (gen\_ai.request.model) và tên phiên bản mô hình thực tế phục vụ phản hồi (gen\_ai.response.model), điều này đặc biệt quan trọng khi xảy ra hiện tượng chuyển hướng dự phòng do lỗi hạ tầng hoặc chính sách điều phối tải21. Đồng thời, các tham số lấy mẫu như temperature, top\_p, top\_k, presence\_penalty, frequency\_penalty và giá trị hạt giống ngẫu nhiên seed phải được bảo lưu đầy đủ nhằm hỗ trợ tái lập chính xác các phản hồi gặp lỗi trong môi trường thử nghiệm20. Đối với các doanh nghiệp hoạt động trong lĩnh vực tài chính hoặc y tế, lớp thu thập dữ liệu bắt buộc phải tích hợp bộ lọc làm sạch thông tin (sanitization filter) để loại bỏ thông tin nhận dạng cá nhân (PII) và hồ sơ sức khỏe (PHI) trước khi ghi dữ liệu vào kho lưu trữ trung tâm18.

### **Phân loại Token và Hồ sơ Đo lường Độ trễ**

Kiến trúc kinh tế học LLM hiện đại đòi hỏi sự bóc tách chi tiết cấu trúc token thành các danh mục riêng biệt thay vì chỉ ghi nhận tổng số lượng gộp12. Chi phí và năng lực tính toán phân hóa sâu sắc dựa trên từng loại token:

| Phân loại Token | Định danh Thuộc tính Chuẩn | Bản chất Kỹ thuật và Tác động Kinh tế |
| :---- | :---- | :---- |
| **Token Đầu vào Chưa lưu** | gen\_ai.usage.input\_tokens (Uncached) | Token đầu vào mới hoàn toàn, yêu cầu toàn bộ tài nguyên tính toán chú ý (attention computation) của mô hình12. |
| **Token Đọc từ Bộ đệm** | gen\_ai.usage.cache\_read.input\_tokens | Token đầu vào được phục vụ từ bộ đệm ngữ cảnh (Prompt Caching), giúp giảm từ 50% đến 80% chi phí và rút ngắn thời gian xử lý12. |
| **Token Ghi vào Bộ đệm** | gen\_ai.usage.cache\_write.input\_tokens | Token đầu vào được ghi nhớ vào bộ nhớ đệm của nhà cung cấp trong lần gọi đầu tiên để tái sử dụng cho các yêu cầu kế tiếp8. |
| **Token Đầu ra Tiêu chuẩn** | gen\_ai.usage.output\_tokens (Standard) | Token được sinh ra trong văn bản phản hồi gửi về cho người dùng, có đơn giá đắt nhất do tính chất tạo sinh tuần tự12. |
| **Token Lý luận Nội tại** | gen\_ai.usage.reasoning.output\_tokens | Token tư duy ẩn (thinking tokens) của các mô hình lý luận sâu, không hiển thị trên giao diện người dùng nhưng vẫn bị tính phí như token đầu ra12. |

Về mặt thời gian phản hồi, việc sử dụng giá trị trung bình số học (average latency) hoàn toàn che giấu các vấn đề suy giảm hiệu năng nghiêm trọng ở phần đuôi phân phối (tail latency)25. Hệ thống quan sát hiện đại yêu cầu phân tách độ trễ thành các thước đo chi tiết25. Time-to-First-Token (TTFT) đo lường khoảng thời gian từ lúc ứng dụng gửi yêu cầu đến khi nhận được chunk văn bản đầu tiên qua cơ chế truyền phát trực tuyến (streaming), phản ánh khả năng phản hồi tức thời của hạ tầng19.  
Ngược lại, Inter-Token Latency (ITL) hay Time Per Output Token (TPOT) đo lường khoảng cách thời gian giữa các token liên tiếp, phản ánh thông lượng sinh từ thực tế của phần cứng suy luận25. Tổng thời gian hoàn tất (duration\_ms) đo lường toàn bộ chu kỳ sinh văn bản cho tới khi xuất hiện cờ kết thúc (finish\_reason), đóng vai trò cơ sở để xây dựng các phân vị độ trễ quan trọng như P50, P95 và P991.

### **Nhật ký Gọi Công cụ (Tool/Function Calling)**

Trong các ứng dụng sử dụng tác nhân tự hành, các lượt gọi công cụ thường là điểm nghẽn độ trễ lớn nhất và cũng là nguồn gốc phát sinh lỗi thực thi logic1. Dữ liệu ghi nhận cho mỗi lượt thực thi công cụ (execute\_tool) đòi hỏi phải bảo lưu:

* Mã định danh liên kết duy nhất (tool\_call\_id) nhằm kết nối chính xác lời gọi từ mô hình với phản hồi tương ứng1.  
* Tên công cụ (gen\_ai.tool.name) kèm theo toàn bộ tham số truyền vào dưới dạng JSON có cấu trúc (gen\_ai.tool.call.arguments)1.  
* Tải trọng kết quả trả về từ công cụ (gen\_ai.tool.call.result) và mã lỗi chi tiết (error.type) trong trường hợp tiến trình thực thi thất bại8.

### **Đánh giá Ngữ nghĩa và Cờ Ảo giác (Hallucination Flag)**

Một phản hồi kỹ thuật trả về thành công không đồng nghĩa với việc nội dung đó đáng tin cậy về mặt ngữ nghĩa1. Dữ liệu viễn trắc của mỗi lượt suy luận do đó cần được tích hợp thêm các trường đánh giá chất lượng đầu ra2. Các trường này bao gồm một cờ nhị phân (hallucination\_flag) để phân loại trạng thái sai lệch dữ kiện, kết hợp cùng các thang điểm số liên tục từ 0.0 đến 1.0 nhằm định lượng mức độ trung thực ngữ cảnh (faithfulness/groundedness), độ liên quan câu trả lời (answer relevance) và độ chính xác của tài liệu truy xuất (context precision)5.

## **Thiết kế Lược đồ Cơ sở Dữ liệu Phân cấp trên MongoDB**

Cơ sở dữ liệu MongoDB đóng vai trò nền tảng trung tâm để tiếp nhận, lưu trữ và xử lý truy vấn phân tích cho khối lượng dữ liệu viễn trắc khổng lồ. Việc lựa chọn mô hình lưu trữ quyết định trực tiếp đến thông lượng ghi và chi phí tài nguyên hạ tầng29.

### **So sánh Document Collections và Time Series Collections**

MongoDB hỗ trợ hai mô hình lưu trữ chính cho dữ liệu dạng chuỗi sự kiện: Bộ sưu tập tài liệu tiêu chuẩn (Regular Document Collections) và Bộ sưu tập chuỗi thời gian chuyên biệt (Time Series Collections)29.

| Tiêu chuẩn Đánh giá | Regular Document Collections | Time Series Collections (MongoDB) |
| :---- | :---- | :---- |
| **Cấu trúc Mô hình Dữ liệu** | Hỗ trợ cấu trúc tài liệu đa dạng, linh hoạt nhúng các mảng và tài liệu con lồng nhau ở độ sâu tùy ý29. | Yêu cầu định dạng cố định với các trường bắt buộc gồm timeField, metaField và các trường đo lường định lượng. |
| **Khả năng Ghi đè và Cập nhật (Updates)** | Cung cấp đầy đủ các toán tử cập nhật nguyên tử linh hoạt (\$set, \$inc, \$push) trên mọi cấp độ tài liệu31. | Rất hạn chế: Chỉ hỗ trợ các thao tác sửa đổi cục bộ dựa trên metaField, không tương thích với việc bổ sung dữ liệu bất đồng bộ30. |
| **Ràng buộc Duy nhất (Unique Constraints)** | Hỗ trợ toàn diện việc tạo chỉ mục duy nhất (Unique Index) trên bất kỳ trường đơn hoặc trường phức hợp30. | Hoàn toàn không hỗ trợ chỉ mục duy nhất trên các chỉ mục phụ30. |
| **Hiệu năng Truy vấn Cây Phân cấp** | Tối ưu hóa tuyệt đối cho các truy vấn tra cứu theo điểm (point lookup) và truy vấn cây Trace dựa trên chỉ mục B-Tree29. | Kém hiệu quả; cơ chế nén theo bucket làm chậm các thao tác ghép nối dữ liệu để tái lập cây thực thi29. |
| **Ứng dụng Thực tế Đề xuất** | **Lưu trữ dữ liệu viễn trắc thô: Bảng Traces, Spans và Kết quả Đánh giá Bất đồng bộ** | **Lưu trữ các số liệu đo lường đã tổng hợp sẵn theo chu kỳ thời gian (Pre-aggregated Rollups)** \[cite: 33\] |

Trong quy trình vận hành thực tế của các nền tảng LLM Observability, các kết quả đánh giá ngữ nghĩa (như chấm điểm ảo giác hay phân tích an toàn) thường được xử lý bất đồng bộ ở luồng nền và trả về muộn hơn so với thời điểm ghi nhận span ban đầu34.  
Các hạn chế khắt khe của Time Series Collections trong việc cập nhật dữ liệu tài liệu sau khi đã ghi khiến mô hình này trở nên không khả thi để lưu trữ các Span thô30. Do đó, kiến trúc tối ưu là sử dụng **Regular Document Collections** cho bảng dữ liệu Traces và Spans nhằm đảm bảo tính toàn vẹn và khả năng cập nhật linh hoạt, đồng thời chỉ cân nhắc áp dụng Time Series Collections nếu cần lưu trữ các số liệu đo lường thống kê đã được tổng hợp trước theo từng phút hoặc từng giờ29.

### **Lược đồ Lưu trữ Tối ưu (Trace-Span Schema)**

Nhằm triệt tiêu nguy cơ vượt quá giới hạn dung lượng 16MB của tài liệu BSON khi ghi nhận các phiên làm việc kéo dài của tác nhân với hàng trăm bước ra quyết định, hệ thống phân tách dữ liệu thành hai collection có quan hệ liên kết: traces quản lý phiên tổng quát và spans lưu trữ từng mắt xích thực thi chi tiết7.

#### **Lược đồ Collection traces**

JSON  
{  
  "\_id": "tr\_8a7f9b2c4e1d3a5b6c7d8e9f",  
  "workspace\_id": "ws\_enterprise\_banking",  
  "project\_id": "wealth\_management\_agent",  
  "conversation\_id": "conv\_4455667788",  
  "session\_id": "sess\_9988771122",  
  "user\_id": "usr\_banking\_1092",  
  "start\_time": ISODate("2026-10-06T08:15:30.000Z"),  
  "end\_time": ISODate("2026-10-06T08:15:34.820Z"),  
  "duration\_ms": 4820,  
  "status": "success",  
  "root\_span\_id": "sp\_root\_001a2b",  
  "total\_tokens": {  
    "input": 4500,  
    "output": 620,  
    "cache\_read": 3100,  
    "cache\_write": 0,  
    "reasoning": 256  
  },  
  "total\_cost\_usd": 0.01285,  
  "has\_error": false,  
  "has\_hallucination": false,  
  "tags": \["production", "vip\_customer"\],  
  "created\_at": ISODate("2026-10-06T08:15:30.000Z")  
}

#### **Lược đồ Collection spans**

JSON  
{  
  "\_id": "sp\_child\_443322",  
  "trace\_id": "tr\_8a7f9b2c4e1d3a5b6c7d8e9f",  
  "parent\_span\_id": "sp\_root\_001a2b",  
  "name": "chat gpt-4o",  
  "span\_kind": "LLM",  
  "operation\_name": "chat",  
  "provider": "openai",  
  "start\_time": ISODate("2026-10-06T08:15:31.100Z"),  
  "end\_time": ISODate("2026-10-06T08:15:33.750Z"),  
  "duration\_ms": 2650,  
  "latency\_metrics": {  
    "ttft\_ms": 285,  
    "total\_ms": 2650  
  },  
  "model\_config": {  
    "request\_model": "gpt-4o-2024-08-06",  
    "response\_model": "gpt-4o-2024-08-06",  
    "temperature": 0.1,  
    "top\_p": 0.95,  
    "max\_tokens": 1500  
  },  
  "usage": {  
    "input\_tokens": 2100,  
    "output\_tokens": 420,  
    "cache\_read\_tokens": 1536,  
    "cache\_write\_tokens": 0,  
    "reasoning\_tokens": 0  
  },  
  "cost\_usd": 0.00561,  
  "io": {  
    "input": {  
      "messages": \[  
        { "role": "system", "content": "You are a professional financial assistant." },  
        { "role": "user", "content": "Analyze the liquidity ratio for client portfolio 889." }  
      \]  
    },  
    "output": {  
      "finish\_reasons": \["stop"\],  
      "content": "Client portfolio 889 maintains an optimal quick ratio of 1.45.",  
      "tool\_calls": \[\]  
    }  
  },  
  "evaluations": {  
    "hallucination": {  
      "flag": false,  
      "score": 0.02,  
      "model": "vectara-hhem-v2",  
      "evaluator\_type": "nli\_classifier",  
      "evaluated\_at": ISODate("2026-10-06T08:15:35.050Z")  
    },  
    "faithfulness": 0.98  
  },  
  "status": {  
    "code": "OK"  
  }  
}

## **Quản trị và Tính toán Chi phí Thời gian Thực (Cost-Awareness Engine)**

Quản trị chi phí token là bài toán sống còn khi vận hành ứng dụng AI ở quy mô lớn2. Một nền tảng quan sát phải có khả năng định giá chính xác từng vi giao dịch suy luận dựa trên cấu trúc biểu phí linh hoạt2.

### **Bảng giá Động (Dynamic Pricing Catalog)**

Cấu trúc giá của các nhà cung cấp mô hình trí tuệ nhân tạo liên tục thay đổi và phân nhánh theo nhiều chiều kích: phiên bản mô hình, thời gian hiệu lực và các chế độ tối ưu hóa bộ nhớ đệm23. Bảng giá được lưu trữ tại collection model\_pricing, cho phép hệ thống tra cứu linh hoạt biểu phí chính xác tại thời điểm truy vết phát sinh:

JSON  
{  
  "\_id": "price\_openai\_gpt4o\_2026\_q3",  
  "provider": "openai",  
  "model\_pattern": "^gpt-4o-2024-08-06\$",  
  "effective\_from": ISODate("2026-07-01T00:00:00.000Z"),  
  "effective\_to": null,  
  "unit": "USD\_PER\_1M\_TOKENS",  
  "rates": {  
    "uncached\_input": 2.50,  
    "cache\_read\_input": 1.25,  
    "cache\_write\_input": 2.50,  
    "standard\_output": 10.00,  
    "reasoning\_output": 10.00  
  }  
}

### **Công thức Toán học Tính toán Chi phí Chi tiết**

Chi phí tài chính của một Span suy luận (![][image1]) được thiết lập bởi tổng chi phí xử lý đầu vào, chi phí tạo sinh đầu ra và các khoản phí phụ trợ từ công cụ ngoại vi nếu có23:  
![][image2]  
Trong đó, chi phí xử lý đầu vào (![][image3]) phản ánh trực tiếp hiệu quả của kỹ thuật Prompt Caching23:  
![][image4]  
Các biến số được chuẩn hóa theo quy chuẩn OpenTelemetry như sau:

* ![][image5] là số lượng token đầu vào thực tế chưa được lưu trong cache, được tính toán thông qua hiệu số ![][image6]. Phép trừ này tuân thủ nghiêm ngặt nguyên tắc loại trừ tính trùng lặp (non-double-counting) của OpenTelemetry, bởi vì các token đọc từ cache vốn được định nghĩa như một tập con của tổng lượng token đầu vào12.  
* ![][image7] và ![][image8] lần lượt là số lượng token đọc từ bộ đệm và ghi mới vào bộ đệm cache8.  
* ![][image9] là đơn giá tương ứng cho từng loại token tính trên một đơn vị (được quy đổi trực tiếp từ mức giá trên 1 triệu token của nhà cung cấp).

Chi phí sinh văn bản đầu ra (![][image10]) bao gồm toàn bộ token phản hồi hiển thị và token lý luận nội tại12:  
![][image11]  
Tổng chi phí của toàn bộ phiên làm việc Trace (![][image12]) là tổng tích lũy của toàn bộ ![][image13] spans cấu thành nên phiên giao dịch đó2:  
![][image14]

### **Cơ chế Cảnh báo Ngân sách và Phân tích Bất thường**

Kiểm soát chi phí theo thời gian thực được tổ chức theo cơ chế ba tầng phòng thủ:  
Đầu tiên là cơ chế theo dõi định mức tiêu thụ của từng đối tượng khách hàng hoặc dự án (tenant quota tracking). Ngay khi một span hoàn tất tính toán chi phí, một lệnh cập nhật nguyên tử sử dụng toán tử \$inc sẽ được gửi tới MongoDB để gia tăng trường current\_spend\_usd trên tài liệu ngân sách tương ứng mà không gây ra hiện tượng xung đột dữ liệu (race condition)31.  
Thứ hai là hệ thống cảnh báo phân tầng dựa trên ngưỡng chi tiêu. Khi ngân sách lũy kế chạm các mốc ![][image15], ![][image16] và ![][image17] hạn mức phân bổ của chu kỳ thanh toán, hệ thống sẽ tự động gửi thông báo viễn trắc qua Webhook hoặc Slack tới nhóm quản trị kỹ thuật.  
Thứ ba là cơ chế phát hiện đột biến chi phí bất thường (burn-rate anomaly detection) kết hợp bộ ngắt mạch tự động (Circuit Breaker)21. Trong các hệ thống tác nhân đa bước, lỗi phân rã mục tiêu có thể khiến mô hình tự động gọi lại chính nó hàng trăm lần trong vài phút mà không tạo ra kết quả hữu ích1. Nếu tốc độ phát sinh chi phí hoặc số lượng span trong một Trace vượt quá ngưỡng phương sai an toàn, bộ điều phối trung tâm sẽ ngay lập tức ngắt mạch kết nối tới API của nhà cung cấp LLM, ngăn chặn nguy cơ cạn kiệt ngân sách ngoài tầm kiểm soát21.

## **Phương pháp Phát hiện Ảo giác Tự động (Automated Hallucination Detection)**

Trong các ứng dụng doanh nghiệp, sự xuất hiện của thông tin bịa đặt hoặc mâu thuẫn dữ kiện không chỉ làm suy giảm trải nghiệm người dùng mà còn có thể kéo theo các rủi ro pháp lý nghiêm trọng5. Cơ chế phát hiện ảo giác tự động phải được nhúng trực tiếp vào quy trình viễn trắc của nền tảng2.

### **Phân loại Lỗi Ảo giác**

Các hình thái sai lệch ngữ nghĩa trong môi trường sản xuất thường tập trung vào ba nhóm chính:  
Hình thái thứ nhất là lỗi không trung thực ngữ cảnh (Faithfulness/Groundedness Failure), xuất hiện phổ biến trong các kiến trúc RAG khi mô hình tạo ra các khẳng định mâu thuẫn hoặc không được chứng minh bởi tập tài liệu tham chiếu đã cung cấp5.  
Hình thái thứ hai là lỗi mâu thuẫn dữ kiện khách quan (Factual Inconsistency), xảy ra khi mô hình khẳng định các thông tin sai lệch về thế giới thực dựa trên các tham số nội tại suy đoán thay vì tri thức chuẩn mực5.  
Hình thái thứ ba là lỗi ảo giác thực thi công cụ (Tool Hallucination), phát sinh khi mô hình tự tạo ra các thông số gọi API không có trong định nghĩa, hoặc trích dẫn kết quả từ công cụ sai lệch hoàn toàn so với dữ liệu mà công cụ đó thực tế trả về5.

### **Đánh giá Kỹ thuật: Mô hình Chuyên biệt Đối chiếu LLM-as-a-Judge**

Hệ thống triển khai hai phương thức đánh giá bổ trợ nhau nhằm cân bằng giữa chi phí tính toán và độ chính xác phân tích2:

| Tiêu chí Đánh giá | Mô hình Chuyên biệt NLI (Vectara HHEM / Cross-Encoders) | Đánh giá qua Mô hình Ngôn ngữ Lớn (LLM-as-a-Judge / G-Eval) |
| :---- | :---- | :---- |
| **Cơ chế Thực thi** | Mô hình phân loại chuỗi (Cross-encoder sequence classifier) ánh xạ ngữ cảnh thành Tiền đề (Premise) và câu trả lời thành Giả thuyết (Hypothesis) để đo độ bao hàm logic27. | Sử dụng các LLM biên hàng đầu (GPT-4o, Claude 3.5 Sonnet) với kỹ thuật Chain-of-Thought để phân tách và phản biện từng luận điểm2. |
| **Độ trễ Xử lý** | Rất thấp: Thường dao động trong khoảng 50 ms đến 150 ms1. | Rất cao: Dao động từ 1.500 ms đến 4.000 ms cho mỗi chu kỳ phân tích25. |
| **Chi phí Tính toán** | Tối ưu: Vận hành nội bộ trên hạ tầng máy chủ GPU/CPU của doanh nghiệp, chi phí biên gần như bằng không16. | Tốn kém: Tiêu tốn thêm lưu lượng token ngoại vi tương đương hoặc lớn hơn chính lượt gọi đang được đánh giá2. |
| **Khả năng Giải thích** | Hạn chế: Chỉ xuất ra điểm số xác suất hoặc nhãn phân loại nhị phân mà không có lập luận chi tiết. | Toàn diện: Trả về văn bản lập luận chi tiết chỉ rõ từng câu khẳng định mắc lỗi logic2. |
| **Chiến lược Áp dụng** | **Giám sát trực tiếp 100% lưu lượng suy luận sản xuất (Real-time Full Coverage)** | **Đánh giá lấy mẫu ngẫu nhiên (5% \- 10%) và phân tích chuyên sâu các Trace lỗi** \[cite: 6, 26\] |

### **Kiến trúc Tích hợp Đánh giá Bất đồng bộ**

Nếu quá trình đánh giá ngữ nghĩa được thực hiện đồng bộ (synchronous) ngay trên luồng xử lý chính, người dùng cuối sẽ phải gánh chịu toàn bộ độ trễ kiểm tra chất lượng, làm tê liệt trải nghiệm tương tác trực tuyến25. Nền tảng do đó áp dụng kiến trúc **Đánh giá Bất đồng bộ Hướng sự kiện (Event-Driven Asynchronous Pipeline)**34:  
Khi một lượt suy luận hoàn tất, API Gateway lưu trữ bản ghi Span vào MongoDB với trạng thái evaluations.status \= "pending" và đồng thời phát một sự kiện viễn trắc nhẹ vào hàng đợi thông điệp (chẳng hạn như Apache Kafka hoặc RabbitMQ)34. Một nhóm các Worker chuyên trách đánh giá sẽ tiêu thụ các sự kiện này từ hàng đợi, thực thi mô hình phân loại NLI hoặc LLM Judge để tính toán điểm số trung thực ngữ cảnh27. Khi hoàn tất, Worker thực hiện lệnh cập nhật nguyên tử vào MongoDB:

JavaScript  
db.spans.updateOne(  
  { "\_id": "sp\_child\_443322" },  
  {  
    \$set: {  
      "evaluations.hallucination.flag": false,  
      "evaluations.hallucination.score": 0.02,  
      "evaluations.status": "completed"  
    }  
  }  
);

Trong trường hợp phát hiện cờ ảo giác (flag \= true), tiến trình worker sẽ kích hoạt thêm một lệnh cập nhật cờ cảnh báo has\_hallucination \= true trên tài liệu Trace cha tương ứng, phục vụ việc phân loại và lọc các phiên làm việc lỗi trên giao diện quản trị.

## **Tối ưu Hiệu năng và Mở rộng Quy mô trên MongoDB**

Khi vận hành ở quy mô doanh nghiệp với hàng chục triệu bản ghi viễn trắc phát sinh mỗi tuần, việc tối ưu hóa tầng cơ sở dữ liệu MongoDB đóng vai trò cốt lõi trong việc duy trì tốc độ phản hồi của bảng điều khiển và kiểm soát dung lượng phần cứng lưu trữ29.

### **Chiến lược Đánh Chỉ mục (Indexing Strategy)**

Các truy vấn quan sát LLM phân bổ tập trung vào ba tác vụ: tái lập cây phân cấp Trace, lọc theo phiên người dùng và điều tra các lượt gọi gặp sự cố29. Thiết lập chỉ mục phải phản ánh chính xác các mẫu truy vấn này:  
Chỉ mục phức hợp (Compound Indexes) đóng vai trò xương sống cho việc tra cứu lịch sử. Trên collection traces, hệ thống xây dựng chỉ mục { workspace\_id: 1, start\_time: \-1 } để phục vụ bảng điều khiển lọc dữ liệu theo không gian làm việc và sắp xếp theo trình tự thời gian đảo ngược. Trên collection spans, chỉ mục { trace\_id: 1, start\_time: 1 } cho phép tái dựng toàn bộ cấu trúc cây phả hệ của một Trace với chi phí quét đĩa thấp nhất29.  
Chỉ mục một phần (Partial Indexes) là giải pháp then chốt giúp tối ưu hóa dung lượng bộ nhớ RAM (Working Set). Thay vì đánh chỉ mục toàn bộ các span bình thường, hệ thống chỉ lập chỉ mục cho các trường hợp đặc biệt:

JavaScript  
db.spans.createIndex(  
  { "evaluations.hallucination.flag": 1, "start\_time": \-1 },  
  { partialFilterExpression: { "evaluations.hallucination.flag": true } }  
);

db.spans.createIndex(  
  { "status.code": 1, "start\_time": \-1 },  
  { partialFilterExpression: { "status.code": { \$ne: "OK" } } }  
);

Việc áp dụng bộ lọc điều kiện trong Partial Index giúp giảm tới 90% kích thước chỉ mục trên RAM, tập trung tài nguyên bộ đệm cho các truy vấn điều tra lỗi kỹ thuật và phân tích ảo giác chuyên sâu.

### **Tổng hợp Số liệu Báo cáo Qua Aggregation Pipeline**

Các chỉ số phân vị độ trễ (P50, P95, P99) là thước đo bắt buộc trong giám sát hạ tầng suy luận LLM vì chúng chỉ ra chính xác trải nghiệm của những người dùng gặp phải tình trạng tắc nghẽn25. Bắt đầu từ MongoDB 7.0, việc tính toán phân vị trên các tập dữ liệu lớn được tăng tốc nhờ các toán tử tích lũy \$percentile và \$median37.  
Các toán tử này vận hành dựa trên thuật toán t-digest, cho phép tính toán xấp xỉ phân vị với độ chính xác toán học cao nhưng tiêu tốn bộ nhớ cố định cực nhỏ, tránh hoàn toàn thao tác \$sort toàn bộ tập dữ liệu vào RAM29.  
Đoạn pipeline sau đây thực hiện phân tích hiệu năng và kinh tế học tổng hợp theo từng mô hình trong một khung thời gian cụ thể:

JavaScript  
db.spans.aggregate(\[  
  {  
    \$match: {  
      "span\_kind": "LLM",  
      "start\_time": {  
        \$gte: ISODate("2026-10-06T00:00:00.000Z"),  
        \$lt: ISODate("2026-10-07T00:00:00.000Z")  
      }  
    }  
  },  
  {  
    \$group: {  
      "\_id": "\$model\_config.response\_model",  
      "total\_calls": { \$sum: 1 },  
      "total\_cost\_usd": { \$sum: "\$cost\_usd" },  
      "total\_input\_tokens": { \$sum: "\$usage.input\_tokens" },  
      "total\_output\_tokens": { \$sum: "\$usage.output\_tokens" },  
      "cached\_tokens\_saved": { \$sum: "\$usage.cache\_read\_tokens" },  
      "latency\_percentiles": {  
        \$percentile: {  
          input: "\$duration\_ms",  
          p: \[0.50, 0.95, 0.99\],  
          method: "approximate"  
        }  
      },  
      "ttft\_percentiles": {  
        \$percentile: {  
          input: "\$latency\_metrics.ttft\_ms",  
          p: \[0.50, 0.95, 0.99\],  
          method: "approximate"  
        }  
      }  
    }  
  },  
  {  
    \$project: {  
      "model": "\$\_id",  
      "\_id": 0,  
      "total\_calls": 1,  
      "total\_cost\_usd": { \$round: \["\$total\_cost\_usd", 4\] },  
      "total\_input\_tokens": 1,  
      "total\_output\_tokens": 1,  
      "cached\_tokens\_saved": 1,  
      "latency\_p50\_ms": { \$arrayElemAt: \["\$latency\_percentiles", 0\] },  
      "latency\_p95\_ms": { \$arrayElemAt: \["\$latency\_percentiles", 1\] },  
      "latency\_p99\_ms": { \$arrayElemAt: \["\$latency\_percentiles", 2\] },  
      "ttft\_p50\_ms": { \$arrayElemAt: \["\$ttft\_percentiles", 0\] },  
      "ttft\_p95\_ms": { \$arrayElemAt: \["\$ttft\_percentiles", 1\] },  
      "ttft\_p99\_ms": { \$arrayElemAt: \["\$ttft\_percentiles", 2\] }  
    }  
  },  
  { \$sort: { "total\_cost\_usd": \-1 } }  
\]);

### **Vòng đời Dữ liệu và Lưu trữ Lâu dài (Data Archiving)**

Các nội dung tin nhắn đính kèm trong các Span viễn trắc khiến dung lượng lưu trữ tăng trưởng với tốc độ rất nhanh. Việc duy trì toàn bộ dữ liệu lịch sử trên các phân vùng đĩa SSD hiệu năng cao của cơ sở dữ liệu sơ cấp là giải pháp lãng phí tài nguyên39. Chiến lược phân tầng dữ liệu theo vòng đời (Tiered Storage Lifecycle) được thiết lập thông qua hai cơ chế chính:  
Đối với các môi trường thử nghiệm (development hoặc staging) hoặc các Span ghi nhận sự kiện phụ trợ, cơ chế chỉ mục tự hủy (Time-To-Live \- TTL Indexes) được kích hoạt để tự động xóa các bản ghi cũ sau một khoảng thời gian quy định (ví dụ 14 ngày), giúp bảo toàn không gian đĩa mà không cần can thiệp thủ công41:

JavaScript  
db.spans.createIndex(  
  { "created\_at": 1 },  
  { expireAfterSeconds: 1209600, partialFilterExpression: { "tags": "staging" } }  
);

Đối với các bản ghi viễn trắc sản xuất cần lưu trữ dài hạn nhằm phục vụ kiểm toán tuân thủ hoặc tái tạo dữ liệu tinh chỉnh mô hình, giải pháp kiến trúc tối ưu là triển khai MongoDB Atlas Online Archive kết hợp kho lưu trữ đối tượng đám mây (Amazon S3)39.  
Hệ thống thiết lập chính sách tự động kết xuất các bản ghi cũ hơn 30 hoặc 90 ngày sang các tệp định dạng Parquet trên Amazon S339. Cơ chế này giúp cắt giảm tới 70% chi phí lưu trữ hạ tầng trong khi vẫn cho phép các kỹ sư truy vấn xuyên suốt dữ liệu nóng trên cơ sở dữ liệu và dữ liệu lạnh trên S3 thông qua một điểm cuối hợp nhất sử dụng MongoDB Atlas Data Federation40.

## **Kết luận**

Việc xây dựng một nền tảng LLM Observability & Cost-Aware Tracing toàn diện đóng vai trò cốt lõi trong quá trình chuyển giao các ứng dụng trí tuệ nhân tạo tạo sinh từ giai đoạn thử nghiệm sang vận hành doanh nghiệp quy mô lớn2. Bằng việc kết hợp các chuẩn viễn trắc mở như OpenTelemetry Semantic Conventions for GenAI và OpenInference, hệ thống loại bỏ nguy cơ phụ thuộc nhà cung cấp và bảo đảm khả năng tương thích xuyên suốt3.  
Mô hình lưu trữ tài liệu phân cấp trên MongoDB chứng minh tính ưu việt rõ rệt trong việc tái cấu trúc các cây phả hệ Trace phức tạp và đáp ứng linh hoạt các tác vụ cập nhật kết quả đánh giá ngữ nghĩa bất đồng bộ29. Khi kết hợp cùng công thức tính toán chi phí nhận thức bộ đệm token, thuật toán phân vị t-digest hiện đại (\$percentile) và chiến lược lưu trữ phân tầng qua Amazon S3, nền tảng mang lại khả năng quản trị tài chính minh bạch, phát hiện tức thời các suy luận sai lệch ngữ nghĩa và bảo đảm hiệu năng mở rộng vững chắc cho các hệ sinh thái AI thế hệ mới23.

#### **Works cited**

> 1. Agent Tracing (2026): OpenTelemetry Spans \+ Tools \- Morph, [https\://www\.morphllm.com/agent-tracing](https://www.morphllm.com/agent-tracing)  
> 2. Observability for Multi Agent Systems | ai-data-science \- Oracle Blogs, [https\://blogs.oracle.com/ai-and-datascience/observability-for-multi-agent-systems](https://blogs.oracle.com/ai-and-datascience/observability-for-multi-agent-systems)  
> 3. OpenTelemetry semantic conventions explained | Engineering, [https\://clickhouse.com/resources/engineering/opentelemetry-semantic-conventions](https://clickhouse.com/resources/engineering/opentelemetry-semantic-conventions)  
> 4. A Practical Guide to Distributed Tracing with Jaeger \- Better Stack, [https\://betterstack.com/community/guides/observability/jaeger-guide/](https://betterstack.com/community/guides/observability/jaeger-guide/)  
> 5. README.md \- vectara/awesome-agent-failures \- GitHub, [https\://github.com/vectara/awesome-agent-failures/blob/main/README.md](https://github.com/vectara/awesome-agent-failures/blob/main/README.md)  
> 6. OpenTelemetry for LLM tracing: a guide to instrumenting agents and, [https\://www\.braintrust.dev/articles/opentelemetry-llm-tracing-guide](https://www.braintrust.dev/articles/opentelemetry-llm-tracing-guide)  
> 7. OpenTelemetry Trace vs Span Explained | SigNoz, [https\://signoz.io/comparisons/opentelemetry-trace-vs-span/](https://signoz.io/comparisons/opentelemetry-trace-vs-span/)  
> 8. Semantic Conventions for GenAI agent and framework spans \- GitHub, [https\://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-agent-spans.md](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-agent-spans.md)  
> 9. Distributed Tracing and Jaeger Explained \- Tiger Data, [https\://www\.tigerdata.com/blog/what-is-distributed-tracing-and-how-jaeger-tracing-is-solving-its-challenges](https://www.tigerdata.com/blog/what-is-distributed-tracing-and-how-jaeger-tracing-is-solving-its-challenges)  
> 10. Traces | OpenTelemetry, [https\://opentelemetry.io/docs/concepts/signals/traces/](https://opentelemetry.io/docs/concepts/signals/traces/)  
> 11. OpenInference and OpenTelemetry for LLM Tracing: A Practical Guide, [https\://inference.net/content/openinference-opentelemetry-llm-tracing/](https://inference.net/content/openinference-opentelemetry-llm-tracing/)  
> 12. LLM Observability with OpenTelemetry | SigNoz Docs, [https\://signoz.io/docs/llm-observability/](https://signoz.io/docs/llm-observability/)  
> 13. OpenInference monitoring & observability | Dynatrace Hub, [https\://www\.dynatrace.com/hub/detail/openinference-ingest-method/](https://www.dynatrace.com/hub/detail/openinference-ingest-method/)  
> 14. Five semantic conventions, one config property (Observing Spring AI, [https\://www\.salaboy.com/2026/05/27/five-semantic-conventions-one-config-property-observing-spring-ai-with-arconia/](https://www.salaboy.com/2026/05/27/five-semantic-conventions-one-config-property-observing-spring-ai-with-arconia/)  
> 15. Semantic Conventions | openinference \- GitHub Pages, [https\://arize-ai.github.io/openinference/spec/semantic\_conventions.html](https://arize-ai.github.io/openinference/spec/semantic_conventions.html)  
> 16. Langfuse Alternatives 2026: 7 Top Picks for Agent Observability, [https\://laminar.sh/article/langfuse-alternatives-2026](https://laminar.sh/article/langfuse-alternatives-2026)  
> 17. GitHub \- Arize-ai/openinference: OpenTelemetry Instrumentation for, [https\://github.com/Arize-ai/openinference](https://github.com/Arize-ai/openinference)  
> 18. How to write semantic conventions | OpenTelemetry, [https\://opentelemetry.io/docs/specs/semconv/how-to-write-conventions/](https://opentelemetry.io/docs/specs/semconv/how-to-write-conventions/)  
> 19. Semantic conventions for Generative AI events \- GitHub, [https\://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-events.md](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-events.md)  
> 20. semantic-conventions-genai/docs/gen-ai/openai.md at main \- GitHub, [https\://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/openai.md](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/openai.md)  
> 21. Production Optimization: Inference Cost and Performance Control, [https\://dev.to/jamesli/production-optimization-inference-cost-and-performance-control-2433](https://dev.to/jamesli/production-optimization-inference-cost-and-performance-control-2433)  
> 22. Compatibility \- OpenArmature Specification, [https\://openarmature.org/compatibility/](https://openarmature.org/compatibility/)  
> 23. How LLM Token Pricing Works: A Complete Guide to API Costs in, [https\://benchlm.ai/blog/posts/llm-token-pricing](https://benchlm.ai/blog/posts/llm-token-pricing)  
> 24. 12 Ways to Reduce LLM Latency and Inference Costs in Production, [https\://www\.kdnuggets.com/12-ways-to-reduce-llm-latency-and-inference-costs-in-production](https://www.kdnuggets.com/12-ways-to-reduce-llm-latency-and-inference-costs-in-production)  
> 25. p95 LLM Latency: Definition, SQL & How to Track It in Metabase, [https\://www\.metabase.com/metrics/p95-llm-latency](https://www.metabase.com/metrics/p95-llm-latency)  
> 26. Managing AI model serving latency: a developer's guide \- MLflow, [https\://mlflow.org/articles/managing-ai-model-serving-latency-a-developers-guide/](https://mlflow.org/articles/managing-ai-model-serving-latency-a-developers-guide/)  
> 27. HHEM v2: A New and Improved Factual Consistency Scoring Model, [https\://www\.vectara.com/blog/hhem-v2-a-new-and-improved-factual-consistency-scoring-model](https://www.vectara.com/blog/hhem-v2-a-new-and-improved-factual-consistency-scoring-model)  
> 28. Hallucination Detection and Evaluation of Large Language Model, [https\://arxiv.org/html/2512.22416v1](https://arxiv.org/html/2512.22416v1)  
> 29. I Benchmarked TimescaleDB vs ClickHouse vs MongoDB for, [https\://dev.to/aws-builders/i-benchmarked-timescaledb-vs-clickhouse-vs-mongodb-for-observability-data-the-results-surprised-me-3d7d](https://dev.to/aws-builders/i-benchmarked-timescaledb-vs-clickhouse-vs-mongodb-for-observability-data-the-results-surprised-me-3d7d)  
> 30. How to prevent duplicates in mongodb timeseries collection, [https\://www\.mongodb.com/community/forums/t/how-to-prevent-duplicates-in-mongodb-timeseries-collection/128141](https://www.mongodb.com/community/forums/t/how-to-prevent-duplicates-in-mongodb-timeseries-collection/128141)  
> 31. Transactions \- Database Manual \- MongoDB Docs, [https\://www\.mongodb.com/docs/manual/core/transactions/](https://www.mongodb.com/docs/manual/core/transactions/)  
> 32. Time Series \- Database Manual v8.3 \- MongoDB Docs, [https\://www\.mongodb.com/docs/v8.3/core/timeseries-collections/](https://www.mongodb.com/docs/v8.3/core/timeseries-collections/)  
> 33. OpenTelemetry Overview: Unifying Traces, Metrics, and Logs, [https\://www\.dnsstuff.com/opentelemetry-overview-traces-metrics-logs](https://www.dnsstuff.com/opentelemetry-overview-traces-metrics-logs)  
> 34. Migrate Langfuse v2 to v3 (self-hosted), [https\://langfuse.com/self-hosting/upgrade/upgrade-guides/upgrade-v2-to-v3](https://langfuse.com/self-hosting/upgrade/upgrade-guides/upgrade-v2-to-v3)  
> 35. Semantic conventions for Anthropic client operations \- gen-ai \- GitHub, [https\://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/anthropic.md](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/anthropic.md)  
> 36. When to Use Micromegas, [https\://micromegas.info/docs/when-to-use/](https://micromegas.info/docs/when-to-use/)  
> 37. What is New in MongoDB 7.0 \- C\# Corner, [https\://www\.c-sharpcorner.com/article/mongodb-7-0-what-is-new/](https://www.c-sharpcorner.com/article/mongodb-7-0-what-is-new/)  
> 38. How to Calculate Percentiles in MongoDB Aggregation \- OneUptime, [https\://oneuptime.com/blog/post/2026-03-31-mongodb-how-to-calculate-percentiles-in-mongodb-aggregation/view](https://oneuptime.com/blog/post/2026-03-31-mongodb-how-to-calculate-percentiles-in-mongodb-aggregation/view)  
> 39. MongoDB Atlas Online Archive—Automated Data Archiving, [https\://www\.mongodb.com/products/platform/atlas-online-archive](https://www.mongodb.com/products/platform/atlas-online-archive)  
> 40. How to Tier Your Data in MongoDB Atlas to Reduce Storage Costs, [https\://aws.amazon.com/blogs/apn/how-to-tier-your-data-in-mongodb-atlas-to-reduce-storage-costs/](https://aws.amazon.com/blogs/apn/how-to-tier-your-data-in-mongodb-atlas-to-reduce-storage-costs/)  
> 41. Zipkin and MongoDB Integration \- InfluxDB, [https\://www\.influxdata.com/integrations/zipkin-mongodb/](https://www.influxdata.com/integrations/zipkin-mongodb/)  
> 42. Online Archive Overview \- Atlas \- MongoDB Docs, [https\://www\.mongodb.com/docs/atlas/online-archive/overview/](https://www.mongodb.com/docs/atlas/online-archive/overview/)  
> 43. Archiving data to "Mongodb Online Archive" or "S3 Archive"? Which, [https\://www\.mongodb.com/community/forums/t/archiving-data-to-mongodb-online-archive-or-s3-archive-which-is-best-in-performance-and-cost/226699](https://www.mongodb.com/community/forums/t/archiving-data-to-mongodb-online-archive-or-s3-archive-which-is-best-in-performance-and-cost/226699)  
> 44. Data Transfer Costs \- Atlas \- MongoDB Docs, [https\://www\.mongodb.com/docs/atlas/billing/data-transfer-costs/](https://www.mongodb.com/docs/atlas/billing/data-transfer-costs/)  
> 45. Atlas Online Archive: Efficiently Manage the Data Lifecycle \- NLJUG, [https\://nljug.org/foojay/atlas-online-archive-efficiently-manage-the-data-lifecycle/](https://nljug.org/foojay/atlas-online-archive-efficiently-manage-the-data-lifecycle/)  
> 46. The Agent Harness: Why the LLM Is the Smallest Part of ... \- MongoDB, [https\://www\.mongodb.com/company/blog/technical/agent-harness-why-llm-is-smallest-part-of-your-agent-system](https://www.mongodb.com/company/blog/technical/agent-harness-why-llm-is-smallest-part-of-your-agent-system)

[image1]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAC0AAAAZCAYAAACl8achAAADD0lEQVR4XrVWTYiOURQ+b0yNjJCMnxRNWSiJrJVkMdJIUoSFHSUWFjOhrChSpqbslGwk7ISdvlBTbIWUxYhEYTNspPE899z3++5773n/zMxTz3fvfc4595573/vziWSZiJA9FFuW0BB5XDpEPer9bQ9bbQAr0NIC1JjnD+0GbuddAaOjTAbwuwbsi+x9YcOIrEaTgCY+ES6Bn8EZxP5A+RscRX0RyvXgJnUr6TmW43YqtICL7XawGnwGzogmF2MF+FLUXkCagqEUx0phmSwtAFfvtWhCo5EtxHkJkq7us9rq0MClCg9Fk7kn6f4NcQD8HosFdEPL+rB0Qwskw0pkTPgnuDm2KLphTLrT0z1Keq0wKJIJVvuH1sOiq7yvZ6mf5rzAGrZk/AnoX1AOJQk3RBqRVaxdmJnWUx8PaxJAPxqPUD5HuSTQa1E6UIj/cGKrNMwbBlDpiO5TPiQmvO9J8FTB0BSlWVSgJoZ7+i24KjY4aDCvwRvgwkDlvb0s0OrQL/q6spw1BkUP4rHYEIBbaGmvmd1H2kdROQu+A3eD06Iv5y3wAfgB3OMD+OzfBRkzCV71+jXwr+ijdhN8Aj4WP1bNYrvr7hd4BFwQ6IvBc6KvpUJ7Ot5ti5xWPdsu+uQf8joXge1tol+FSRFD4JSvE7xG//g6vwRtI9o00y6IbGzA736UB0X/X4QT8C4OV0Qnyi/03mtM+iNcWBI8Ix3wtmggV34C3AtOBiMzwXwSedJjPbPCTN9UIy1ocuWIteBTb9OkWarjOvATeBncCe5wqshy8BV8tog7DxmSzoykrYQawwwe1sLZxrxLvj2GvR5ujxOikyA2gt9E/0nya4zAfYoxWcVKEzqMmU8RJS4vwAvgGdFDRzDpr+Adb+MB3eVtK0UPM5O/Do6DF319GoNwm/GQvhHdcjzUEo6e5OGERG0Jt5cz3R6zhZWLpbVF1MdWKLyuuEo8ZPlVF8Ee2VZzeCuLnHME3jJhd9GDMzcjte8ljojbFpr4iO1maQ65wZWlXkS5sdxChNZqz4LdcM2lf250Z6ty6eISAAAAAElFTkSuQmCC>

[image2]: <data:image/png;base64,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>

[image3]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAADEAAAAaCAYAAAAe97TpAAADB0lEQVR4Xr2WOYgVQRCGq9m3sOJ6oeguCBoJgoFgYGZuoIgIioiYKYiZuGpsYmRkIiYGIpiKeLDIQzNzMTJY0cDANdJU/+rqnj6mao63ix/8b7q7ju6antczRJuNM9rmUHtk8+DcUS06Vqr6txnoNg4raRy37MOxMljjw1Ciy6HQW4SWofncpvTLipXsDV02ps+ek3zVxd+DvkN/oXXoDyy3oC1oH4AOR///jqtX3IYXeR9ag65AO0LIdugp9Ab6Au0K/ol8J0YzU5DKElK9J7n7XEzNbugjiT0wcPKBboJ2N4wEfjj5vyBZ3HN05suQoncW+pkP2BgTjybl6ViXhwv4BR2JAy0XGeAipsV423Nz6UvPdudoH0kRz6BJsqgch07UgxvHnC9DfCzPCyRFnM4HG2crKtJn72Oj8WABegl9gLaVppBdn+Q2tvAyWdYe8hs0U4IC519mUzQg324MCteg66HNx+wqtDWZR1Cnr/sC574Zrr08Ji5ECrLA+4JeQ8ek63bCf0Gfu6Jw0iLMMX4XPaD65rZ2T3r8n/iMJv/BLfC2pofQREK0NGFMW5OK5djkOY/ft9CiNpsGH6+/oYvQHA8EV97KO9BS8IvcJTlq411aI9nR+E31JFwZ3r11zhhyXpK+n2M/Lt+gU8EXcc2jvQKH2C4x6jhE6W3MBT2C3kE/EHEjdwysUFWEk3dIwK269CyjCPc12ZqFM/xxyTcgK6LJW88h1AVUfb5VB3E9A50j+cjzu5J5ROoJ8oUwU0o23om8iHCYeJZxyvUU4do7kVMXNQgJMosIOXNbXQR2whU74TqL8O0893CagKyRJTGLCEypLML/BwLNf4LkMOHjmmP5o5NPwClJ7FXoE7SH5OmYFat2a1wl7gQfyXspPqIhRbjwS3fOyeLTaeS8L389Z4/1qLkrRsWycxNQP06eUenGM1t6I+oo9Irk1DtZ2RT0LPqoxSjvQc78GETHiRWjjwr5npp+pqEheLghvjTQqc2MYRU+i54qP5ec7tKmx6/L3GWr+QezhWQVPU4DgQAAAABJRU5ErkJggg==>

[image4]: <data:image/png;base64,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>

[image5]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAF8AAAAaCAYAAADR2YAqAAAETElEQVR4Xu2Zz6tNURTH186PFC9EXmLgFUl+p8hAmQgDQopioAwYGJEeMlDyDzwGkhITEzOSkF4MyMREmVCIREkpAxTW96y9z9lnn3322Wffc72efOr7zr17rbV/rL3OPvfeR/SfKsptoKzN1xxEB0TGRbqNF7peTkwyg8bWuL257/tNaLyQzRDwCZjGD0mLsIK88W6jqrSMKyImv5X1hPWW9Yi1Ao1W3AZ+fYOvlyytKsyGiJGC2PHpfaVHFnTRRyzLWbtZF1m/WddZEy37PNY+1gPWeZ7ZDr7Otuxp/M0V1uHMoc2UKvekiomuL7AR1i/WF9aykkU4RG5EAj130A+ySTXMrMHcC0tYt1lHSKr/BWvQGnCmtpfo43yChMZNsVWquIka97wZL2p8fOBYQeUPsd6RbMBey76Gdc96n9NijDGh7fxK/o1HSZNd0+CGxGMD4HaB9Ztf3CnMymxOAg0jt6LcV5c9jxXmSMHRA9azvmsBrPEKYXOc1aYs3sSkxNbj6y0wkmsquXj8+0i5qmVsHDk4eoZIjpxbrIHcZyyR+f1gvWHNLdnieUWyvm2uQcg3YBLrhN2Qjr+LESUbYDNI8tDFA7iHI6cNvsn52jJ2UW/JRxzivcm3RkUesFFTi6buwJFzl7XSNTBneBpP+XqTZLHVXLjvo0gKckHSekq+CiTfYUbsnMtezTHmIyY2IUeHDZHcmp+peB5kNH4IyKh1gmGWlu00jaTSXHz+geRnLhNYc1hTiqYSwcr3+HcOzrNnrGus6abRGRcPXfd5AE6xRkkShmfCNyoWAhu+qK3VAfjZAj5gIZm7KPtWrX7ydTHrI+uobsdHXfMlz/En+G8kGQtfCPdoG2LM+BjLxC9ivSRZ30PWSZJJof0T1SW/DNaDdYL5JJt2Wb+/qtUK84kGlc1SuJrF2+Cu2O42sv8w1ScfNvxGNKD36ivJ70cAY3iqlSaTVCuq+z0VfdX5w46EIxkACTHzR7EguYjD5j0mGR/zMEUQrvyMvNKwHp18ZeJMQSDx98l6JnR/01R7HOa2UapPvrEB24bJusnEHXiM+3vN19NkJ18V/mYK+uoeO2/4LMS4ADFIOmxGbFOYhzf5Dcdolnzt4m4axhqFXb/viuCMmirf2ADblG0z1Wo4SFLFSBj4QHKc4NdVnz/g/lQ5+eILzlH1hz/cvVL5siw3iSGsyq/E9Sv5QXCLj5IMukXJ+VuffJXblrL269dgM8kxkR1Tug3n+mHWWfL74+yvVn6R/NWsTfo12Eny8H3OOqDb1lG5YDzkxdd98oN1HQe6mMV/Jyg5q3FmxyBx2YTzWVhtFQK22lXUxZh2/XxRuC4g638Vqnh9nMynpURqZxciKSiB9HHSI+uJ7TPW71+l1/UnxieG9UDCiAkhf5Uu5xfbV6xfgY5oHxhLes/pkW3BSEZxxHtqmgOaPXICrrkp4BNLahepcY1EdPwHIuaovBtNikkAAAAASUVORK5CYII=>

[image6]: <data:image/png;base64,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>

[image7]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAFYAAAAaCAYAAAAtzKvgAAAETklEQVR4XuWYy6tNURzHfzuPCHlGQiHSjRAhMnBLIVGkKCllwMCjGCgkhX9ARlK6AxEDE6SIYuA1UsQQeYRQYiDl+n3Xb6+z1/vss8859+F+6svd6/dYa//W2muvs4n6MJnboIka+g24g2bvotn4GKm8pi3lF6NKTGns5G3tquX0odHWhhIZU9EccShB9UihXnw9e2+ykHWH9Zb1irWP/PEeZXWxzhlCnKC83ZAAJVxaQ2s7crO51zGmsLawDrC6Wd9Z83R4Jn+sYO1n/WIdZ61njVAOAxC/sLUW38RsZL0hKe4J26QYzNruNiqC6dIkQ1xjlk9vlKRRhTdL1RSjWNdJrVS1YlHcvZYH0UrWWKetKaoONhwZajOpZ6+PylAuTc2rg3WTZFWeZ3Wz5ZE25ux2rtMkBuCbyrRUwc7SmpxhYrnxiF/I/17O+s36azij4FeKy1YQG0qEBt0bpV3psUr1/jmcdYtkOxiSt+EF9yD/O027RtivkCIsZt0me/8cTbIVnGVh7z/M/5827E1Qq3wn6wtrQ2FrH41sCrl1NesnyUnIo0wG7J1nbIMCL68PJC+0ayQdGaRT20R9p5Jb2Khrr4BFh/N9gPRAYb3I2uwamBkk28Flkm0A24GfzmnQl54f8Bsnk1tYctz8mDSN+iMgHpMoLKXiaALrHsmpIAQKC93gLMOkyco2kTXIbCApVu7rMYYs/6xWWJXVHyhaRhYXvoNJxIqxhMaJvJOoeI+ESBc2x+0XHd0n2UtnkW8Hl1h/SM6wmvGsJyT77lKSPWhX3v4s95lJ8mNjreMPtD9AYXEa4ZtTx3g8PWAa6wUV8U/Zvi23BQdKUgTkxq/CuyTbzOFMXsZgJ8m9zmF9Yh3M23Fv2O6Qdzr/81KmUPXSmfuWRh+p9IrUq9JyIvF7TLKyNetYP0huxAWzj1WJiXpIUkzb3+5icmZvQ12En8qZ2vc/shbBh3WV5ORi4YwW+c0iYMyYHMRDa0hNtooaSrKwMGkLqNiOUGwsCE2pFRvHq2cSFAsrwy6sTPFWkhchVo0urPhnwYlw91gUFo8oYt6T3LQuDCYshVsExKBIOh7Sj/4h1mvWMZL+9RjQfysK21hFc/BNAceQJU77KpKfwwBHN3581VexTRT2B7HC4kz9ldVhjzA5XqMIyk+PoUDCsQ29I3mqALYtLIj5JBNaqbDRkUUNPngRPGedzK+xP+HLGB5fDBjMZn1mnSI5XWh/dKP9Qayw2B/xGO/J25exdminCKEi8MrMMF6AlXqE5InCKQffR0AnST8Y31ySlazhgmffjOuKmNUtV+nQ46naVLifo/D3bTHMPrDazG/CzrfhYFIUFMU13/7smGF/rZ04nFj44zSBmHGmoYcJ3lB7QEnctv+Wkndac4ss5wFDY7ce8zbaYy71sOKqJnGpmqdqXIBSqUo5tYNWdmznajxzIiJhsijrZ1IlpjnQY8/1+g87i5RJ2WZjhgAAAABJRU5ErkJggg==>

[image8]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAFsAAAAaCAYAAADYMiBQAAAEmUlEQVR4Xu2YT6jVRhTGT1BBUbFF6UNUUOlbFFttFREXggtFRVpUBB+oqy7aRYvgRqGbJyroVl2IiKIgLnSniKi46aKiCym0dKOgooiCPJB2UYXW78vMJJPJzGSSe9+7Cv7gu0nm/MnMyWSSG5EomdbE0PlMnQMHRGNZA8ZAcw80ZIyYjSnkEmr305TNTztvr7uvzcHn4mubKAZ5bpe0vthe3DcaHClnT/F5H9gE3UFvn2D7K7TUsa/BQC5je8rS11UXTXDEQcNg6aFbsVCPrWj6CtoOnYT+hy5Ck40RzIN2Qreh49AWaI5l/6DxFCZOHtA6qsYx6D9oDKm+NI1W2h+qh+k0BXnt3sb29CmNN4+vLYUvoGuI/knU7P4LGiqSZfJpbu9K1155iKaKGvuMfa6W5+UywZm9CHoqquAjVo4V0M3yME7Lc0s8Imarku45WFhoFpz9PYENi33dspuLoV1K+jfATOcqM8Zyx2z9ptu5/FFmieBSQlbD719sKcKos6IK/pEeQREzPWsLRkQtJVxWuIRchWb6r1VnjkJvoLmuYYLhsPZDU1xDlS6jr8eYJcRmSNRDkg9Mawkx1JN0ZJv0XGxfX9w2Huu2zLXJdOghDByzYZ21X1CLDOL35BJyA1rmGsAodBe6Iqoo48G3Yort718CnQNtZjjH7FffUa98quiaovNcQriUvJJyPbeh42y9tWHxpjpthk+gSdZxWewc85C0GuqFSMTtlk3MJrPEX+xJiPpMwmMrKdLnO/kP16j72D0P8QQWhTcfktUlJJPP8fsI2qa93kJrRRX+d+21GHoMbdTtvEP2ads/0PfcydSgduStmcwX9dpJFkB/QhszFX9P1HMkBv905f8PoAvQYd0+DVqo98k5iGO4BP2s29hXc9G5dYvN55b5ozcMPahcr+i14xuHKiRnrtHeioeCs/477lj56Gd3zoYXkLOXg/lNVIH57eW1qA7nWLk4KBaZMB/zEhbuOTyX63YW5rS2FcuuM0b7At+C/hD1WYHthStiWWz7cwRpKjYn3DCy0GbGFqGh+gkOBnZWd64SwwPM0vzNZrOUxaY4m4tiW9jLiF1sxjwT9SxhO8WLGCbLC8gPZvifIAdE3WV80Kk7p4T9d2kqNmNYZNOXcqIll60bLARvdzMjDWuhMb3PZwBv/V+grdDf0EptswkVm29AoWdFjBEMHm8W+ZdLFv2MFMtJUZXGYmeqX3xWHNLbw5n5+BYsbtBg4fgkhCyBXkC79PEGUV8NeeubNZfr2ktRnV0k6pY+KCo917492q9WbH1+Xkiu2T9q2ypot96PwXPxUzHXac5qXuTR0pxnbyo2i8qxzBTVZ74afgOt13bCCRQmoYhtYUo+vKzDnPrtXp68bouRx2UmhtsjUv2ubmTnZXEMLJj99pMKZ7PzFpQ/KTjeSvs41DWBylnHvwvqOkTO5Brc45a0DW/rPz409KJurrcYwpZEek7QN5p60mT3kBJipmylLTaFeyUtcZqXz6/e4tDoUIXuLUM6BATomqdTp62I9rGKrnEtSelo2NI7tY8BLsastw3eFYdQ7nfto48PtS4ahgAAAABJRU5ErkJggg==>

[image9]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAABAAAAAaCAYAAAC+aNwHAAABgUlEQVR4Xo1Uu0pDQRCdBVNZCYJFrGzEKj9gLdhICjtLC79Ag42dPyBiEfwECz9AsEvjH1hdBLGysdd4Zmf2MfsIOeRkZ848du7uTYgcrUQVbguiOhNl22ZXtREh0s9ow4VNzGZrdklpaslyAD6Ac/CDCfkZwbkT7Q48AkdSFJC6bYNTuDOcxx/sG/BUeQ6+IrZE/lusqOG7HYMDODYhDjq6J25CtFE8u9j4bMJ6gTWrE3zRE0mDHZHqM9sDv8BDo/o8xxMNJA3KSvUdnYCygzNvBl/aFcewvic5gybfkj6j2cLRNb5/oS3QaTfTDfgav0G+AYGci0Hp5zjT8Qd2/ItmDLazNb6JKfAIgxvwSUfE8nLrwt8C+QXhBhdeKQs87E9OHS9e6vif4H5drX4pQ5lA+4HB17PUR+B1kuWkwrpBH+vnhulaFfnkeZztQKvKWhUYNwtwqrgrtg9mdHudW9t6qT1nE3aaXqrqvYmMZP44LWqlgp0n1wo1HWXwe2Wl8A/rci21RH5WLwAAAABJRU5ErkJggg==>

[image10]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAADoAAAAaCAYAAADmF08eAAADK0lEQVR4Xs1YO4tUMRQ+QQXFUXzA6hbCroXgWxE7wdZmC8XO0kLBrQQRtxLEwnZrLSwEWUSwUNRqUCsFK1ELLbTwBwhW4uM7eUySc5PcZHZ29YNv5uacLyfnJDf3ZoaoFkoaPAouAyHo1beiOmAkdI2K3hWSCK36CiwjZKZraM5INEo+DSvo1TVgArE4xHZwWtjXgRvNZe0oql4q0NatYSJtSo/BX+Af8Bv4ApwBN4C3wXNO/19DF+yqjqvfCT4EH4EHwTXWfhrCt/h+Bn4HD1t7DDGTvRPbK0hhrE4RjoBfwR/UjcbtG2RW+A24NXZPBn4B5PAhSj7hTUhfkyniGml3qBhd8179Qvq2TUSoRFtP1ajvBxf5DpwqBJ5WZkL2elNBvRKoGK4kmSVT6HxZplf0LJkHUgepnpEtJSghpU/ZNLIOCn0XyOzLYyPLKqCbmrV0He1IxBjAOMT3PUq6c3DSii4N0jK6AbqWPAbgELwr7AY+0ix4H9yc8KWaAqNqp/BxpWMeHz5WD9aCD1SuUA/sX7qeyqvWZrEbvCWN1bCBg/jlWCIRLuIpZR4yFk/AXb6pI/AHHxH5rqgB6/n11TepecSJc6sca5SmBx/3PoOHIivRPvAlSTXRfvBA0J5XfqIWlNkODH7A8YNuzjQVJyaTu0pmbAafo5fA57a9QCbWwKYQxNKQsXpxEvxE5jXzEbwDvgdfgXsCncNNjLspaB8HT9hrTnxor0WhOjGfnJnxUM84A/60187n7ppMoXIdyuBzLR8G+F05h647hD8EDxDeslyQS6C+UANZqOvDMD5VKFTU2FZyPxYRMTzv8mq2rqh7b8tCx1hRukilc0C++rQnsB6lcI8qnZBL5jL5xE+Bv8knt0jmJ+B68r+AuO8Hey33qIvlYoexGC7WJbLxoszTZTRCn7dV7qnLQ7CdtwNr7M89PTIXs83q2GZXTW3BN1OCO7lxdKwgfxdrIiUVYOO7YRqGC6Ty1s3A90gNk7ItD2NFzHRSdB4f/JTn19uM8NYhE1pD+mR7FcEnMwf3b8Y/RGEmIldBJ5GVCkf5hl1JVIxXIUlgvF41+AtfAGtCxMydIAAAAABJRU5ErkJggg==>

[image11]: <data:image/png;base64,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>

[image12]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAC8AAAAaCAYAAAAnkAWyAAADGUlEQVR4XrWWT6hPQRTHzw1FXjzU4xX1nlDkXyk72ZIsFFkoGwsKWUmyUWxspWxY/BZKkZIUO8XqKaWEhbcgsZISCws93zNn5s6/M/fO7/341Pd3Z845c+bM/c29d4giGrWZ0+nU3damuf47ZtKumbt8IU0pVLdW0w4vThBTEzMS2QRi8OYkIOo2prsKmoTGqGm9i6ClrjMsWU0lqgNjeNhj6A80B32BfkNT0BLoFnTMBReZ5+SjsAZ6AD2EtkELrB3X5hWuT6Ef0A5rN+h1BlYtwNg0h1D26OyEPkG/SBkLwxWSf+IltMIZNSJzISajNk5hhqSwi1ROMwnPR6rZMhGldNZecmf4wPTmcOFv0JgQj5qRH9wZuDanDg2XQc3UhzY4SySGaeLiGzoTOxMaU/xhkoc2Jksc0+Mmvdo6TpLs812pQ6dmog5fh6sPP1RaY9Az6A5bWucIE/QzXHJXlDbKFT/gjhYQcBdaFvTPm9+eQY6qsOju9Y9YCN0nW3wPl82vz3mtbRn6JxPCuJ4xxq3FNK2ZH9QnpD2InilonWnJIP5VFqxNRItJ3lR89UjoOC4TJB/B0Ms7go8mWcLA0Db5KDALbfc+wxboOXQksYNmkGTmxbyDNkD3oLPQa5LjBLMe2mfbXBh/W5jdJC+MEySxN0gKY/G/y7ujJVsN2At9gObgfI/rbegt9ALaxAHt0+xHp3ee+7wFw8n4EMdHDL7DvKgL1r6f5JiR8o1kEfxPsY5Dq8MArXiGJ+EPEL/LD1IySEErfiCH0Zaj6M7Cch3tA+SL5yvf7RS2ccGueJY7X1lK5Q+HK/4UyTdigLxmKwXpv0N7bJvPQ5dItuYh6KcLCvhK8t0RtDo1m6fay8dmPITNaZJTprnz3m34DK217Y3QVatp4uOIT7cVOofOTVwfkX95LA/aQxKtI1sU7+eVoSOLEMatNFpfMpbfTPIW8p9OyqLmQ20KLU6zObp8OcNFS3zXmKKvUXxiyMyU2rSIefNPk7X03ZeWqiAXVRc8IsEkySqG/hea6CEpUxdFNrAmOik1XEQy/C/aQ1GoSRNRJgAAAABJRU5ErkJggg==>

[image13]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAsAAAAcCAYAAAC3f0UFAAABb0lEQVR4Xo2TPUsDQRCGd8BAJPELgiLkP1jZWNvYWIuFnfgT/AU29mJtK/Y2KVIKVhaWFkpaWwvB6DM7u3uzlyM45N2ZeefjZucuISwT0Z+0mMo135SPZbuVn6WESzx36CjMIzRULIvunoh8YH1jX3TUVu6Iumf0F9hvQrl7aVoeqclvYMeYaiYn5nyCB7DiOGdIHjsSv+ByYdIFsfgcHFashJ5bQqHXOGdgnBi95AuBR/TQ5cXKY84rjANwDVbhjgg9oTeqPXBq4j24AYMU63Hsmm2EJg84JkAvqOs7DbGzz2qsMZhBbOGdY/+gb0VXqNuqs3UDMk8r1MtMsd9JYAQ5C/mCViDslhGsBQGZYryCEbiD7+fOvC3hrYm+Pa3mcjIR7R7COsyJpSWB3ET1PYEMUdvO/4+4zLi4eDHPL22VgnZBH0hSOmlnSyhP8VL7XdGuD9/N6P825Tku3kiapN2gxDJVFbWkIykbHVWtnD+UTSPI12VTzgAAAABJRU5ErkJggg==>

[image14]: <data:image/png;base64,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>

[image15]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAACYAAAAZCAYAAABdEVzWAAADP0lEQVR4XqVWTYhOURh+31CKMf4iNRI7/03CAjvEYqQohT1rithbmGIhIrEYJfnNAll+NRtFiRILyliYJJSyUj7Pc99zzz3n3HOv7xtP85yf9+d873nPOe8dkZ6gqSBBi96rEpuaS03g0CRvRD8OZqtT8GlGoO9vYZkLToskdfeZqcCjbtuMyNZNylwEmAFeBl+Bd8D5odJDZRB8nIpTcHcLUmEduphNIhwE5wTz4+AbkLanYP0e/V6xgAn6rwNfim0g2WQEXY+mC34GPxVU14u8BteamUyg/QLeBq+CHyH7jgWHnX6hWFBjbr4CbQe8CDJArjcpXFPlLfqhwi5FEOERjPeLcSc4hPkW9O/A4eC4nov9CIMaVfVZKC02oPsFnnSi2eBDMXkJZvQSOD2Q1eGCOxNLC/D8DySyDriEg0zaCWb+J3jazQfU7hkzRyCzOg7nJFMNqwEHkzmSIVekuhclOuICawDv2zPwpi2hazC+L5Y54hGEe7y1Qz+vfTO4KBWKBcbdcyM8zlVSbNf+HKj7Cm4qbFQOe03tCFsCqqv0KJoPqdThhfIHnRO6s2KPJvhxF6RfuBgwk2Fp2ChWTn6AswJ5Jns2L4/iXqpKzR1GxAKDj9I3QeHF5gQ6ZotYLfY694kV4PNSHHsbVHah+SPV5W2GLbUV/I3xN/QrIz1hNjzScbHSQAlfNV/3PGf1FMLlxaglvAtiGTjGSZIpPgTWuR2VyJcH0pWEaPXyCMsLz2AYVEfKB6FyDe12pw/hFxoQ21kXIh5RlGC118igzwU+5VFOalUSwthwhNGF5xoTEgSmRanSkZZk+RrUVfvBHG5JfFm5e15gq/wxmK0wuwQ/2swgE8BEEHcldw0CUMm7wgzspiCzC75CvFi9Do6JfWb4wlLAVZmtzBLKY+WVYI3j/Ib4ehkeUTXmaJvYecf/rsRYKvbpOiTJJykAM/ikmkbxcW0GzZL0AFxm6sweiAaxoVWZBQOO6lN9DeUd438gCWqGAdp0JbyNG/Tik6Jnn74NQ4eMc0b0T1Q+Ld4tqv/DlBYOnHrwp0m7WZM2I8+ImtFknJPnZD0jdM4slFPXv/hEIquMUYKCiUcw7kH8Fz5mcb4kCEI1AAAAAElFTkSuQmCC>

[image16]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAACYAAAAZCAYAAABdEVzWAAADa0lEQVR4XsVW3YuPQRQ+01K2JZ/RZstHbjbytSE3lFAuyEdKKJf+AGXjyo1bV6Q2JUpbtHKBXP5qS8qFyKZYtetihTal7KX1PHNm5p2Zd34f6leefk/vO2eeOefMmY/3J2KMGImQNBxoC/aSoI6SqmT7d3THi3hHXXOXI3ds262ruAz2ntyYYVHcKHoh0mDayBY6Q7LGHgvB2+Bb8CG4ImhS6VLwWWJpAcxSdmL82rwjAt2vBvdqRWqJXQInwDXgFfRPQnLcaMIEB2wF34hOoC04u5/gPdFB+9Nu63E9Hi/B9+AIDJ9g3R5JVokmRR/ERrAB3gQnwS/gV/Adxn0AB5yuPj2Ha+DV2ADhLB6jeFkQmf+AB6umGRTVMTB9D4G/wWEXaDH4xNlVYWxFb4HWr0kycg1nXA6+Bs9l/dN4TEm1rAwyiz4m49EPToMTRqu1DfwlYZJmiehKsHLEDnAcHPBZhlycIIZ3fjSxGmuLK0TntFHvHTHZhmiVWBVu6FfgAxdyCziGN+qIp+Ax966wjlySoa0oJyaGtnnwpDMwMGzGJubgE6POjz8L/gB3i+7D82q2EcMSlqFZxdUblmyPiVaLAdlHMHComEMhsdhtsORXwy7R64SHrc9piuDAj+C60DbyDXIGvOhsR6SjxCRZGfd2WbRaxGbR03kKHT3gDadpilFwTnQQjrz5jOe80YSIIdNpYhYhFpfUbXhr5AnmYeOhI16AG/jSKjt+IlaKapgEr4JBNyLZ/A48dQzKCXF5LEIAE5ZQN7wJN0BDdFLU3jH2gJXT6kXHpsw2h88Rq+g3K53yKuCV4OEPzpTYayV1bqol9D76jeob4hIDrgurXc7LnrwxsNf1s/x0mstnYLkr4fNi8MmxV8WeSOPBah3KbFwRVnDcsNrq/ZFwVYg8mqgTLsmIqJBL479tsf4A+F10P54R1Z1WSeKVd3eYWOhRFZd1RvSOI+4LYzlR6U/DPtHb/4TRfdYMPN6HwQvuPYtuwRv+eWKpwL9CTJqH67FUN4GinleGXBC38746WO2+XJa1ucf4D6QdOCx3laKqTK7L20RkC6+mLM3QQtKiK4aThVyLw9yuSf9GpGjR1XXU8yxt604Ql7uGepiOEQ+L3o2vYKGSavH9UUcnOVTzaC9uq2iS/H9FPQ9jf38BB9uDy1wER3MAAAAASUVORK5CYII=>

[image17]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAADAAAAAZCAYAAAB3oa15AAADZklEQVR4Xr1WTYhOURh+T2OKzIRoUCNSFhOFLCbys0FZjA0LZWE5khVlKNlYzmZSUn7SrJQkFigpwmZYWEmJxYgkSdRYEON5zs89P/d8997vm2mevuc797znOe9933Pee+4VaQSlf3OBWb1NzlnO5pAby9lmhKzDrDFBE02BxuIecDnYnQ6EgLfe1NYIOoyqWDodMzgLyXu0t8GX6aCH2oa/Z77rRyIk9lVx16FQLQbXSbJyiY+VsGxF25cO2c43cIO17MDfOXCplRALwdPgD3C/VgWDBRIjt3MU/F1YYsEKMSv2BbwrJojjYFcoAnaBr8DLyrSvw0HYFqF5JCZIYh54AZwAP4EfLL+CYyqNgnAW23Yps6qsySfgtB0OcQichu5wYJsP3gM/2j4DuQF+LhQGA9bOcWILOJ5ENRJ3ddkMJjaPckoaUQKJhoH+AbfHZsWVcwkPYBJ3Ja3pZWKSWsuOMu14pIgXhomeEi1tEWkLVO3AJDglZvVCcOWm7Y2GzLX2EYJ+ad9n+wvErLA7XXow3T4PGgeEZVYbe1mgE1D5HWDwVQmwnOx1ywSGA6/0xUC5ylxtV15rwInw3uUwM7CiYAdUOrEmAT23OgFVqnOL4k5HwWtgtzIn3EkxBwUf5gZ5qEwJ+Wk+gciVGrE7lkmgELodGKmIYzP4HFxt++fBt7bPU0sfpXWIdiABgldTyu5AMNp8B+xJU/JswEOCJeUE3yU+mW6JeXYy8B7LO+AxKdUlRJQeYuvaJTDUInzW6yXxzwGR6h+A/fnpHlECiZYvnn/g7tgsV8UnsBH8KcmLS8wLkrU8UPJqwDdxXzJmEyhwx+1+ayhdb3xzcjIfpGIAv35cvAGfiqlJYlDMrow5pZha/avX1IDtGXCPlzizXvGLYs78FFysYV5YR/fBJX44htviHMNV2AS+A1+AJ8TU6XXlPwlMMYgcA6+AB237S4+UwZpn7bsFCfEQM25iGk8jzg2eh5wropW9gBbQ4U4xwQUffaXJTPwIuFdcgrGEO/oYtvXeZAWm4ThPJb7wyCBJXRGmDUzNUSuuFRD8AOzNSr2NGn7NknOMMDC3YFWYuWCWYbe49rZOEJZENKnWQzvo0Fm707L6rHF20J7r9tRzgnJIKmfM26qQ06e2tN8Jan3UCjrHf1dAnQU3IOfZAAAAAElFTkSuQmCC>
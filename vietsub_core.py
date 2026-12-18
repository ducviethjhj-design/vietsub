# -*- coding: utf-8 -*-
"""
VIETSUB CORE — lõi của tool (tách từ final.py).
Prompt, dịch theo batch + context, retry, parse... giữ NGUYÊN từ bản gốc.
Chỉ đổi: bỏ menu console/Docker, thêm hook hỏi-lại cho giao diện,
sửa create_srt chống đè timing, thêm run_job() để app gọi.
"""
import os
import re
import json
import time
import threading
import unicodedata
import requests

import app_paths
import cuda_setup

CANCEL_EVENT = threading.Event()   # app bấm Hủy -> set
ASK_HOOK = None                    # app gán hàm hỏi "thử lại / bỏ qua / hủy"

G4F_PORT_CANDIDATES = [8080, 1337]
G4F_API_URL = "http://localhost:8080/v1/chat/completions"

AI_CONFIG = {
    "mode": "free",
    "provider": "API miễn phí",
    "url": G4F_API_URL,
    "api_key": "",
    "model": "",
}

# Danh sách model dự phòng. QUAN TRỌNG: tên model của g4f đổi theo từng bản,
# nên app sẽ tự lấy danh sách thật từ /v1/models của g4f khi khởi động
# (xem lay_danh_sach_model). Danh sách dưới chỉ dùng khi không lấy được.
AVAILABLE_MODELS = [
    "auto",
    "gpt-4o",
    "gpt-4o-mini",
    "gemini-2.5-flash",
    "deepseek-v3.1",
]

# Danh sách ngôn ngữ nguồn hỗ trợ
LANGUAGES = {
    "1": {"code": "zh", "name": "Tiếng Trung"},
    "2": {"code": "en", "name": "Tiếng Anh"},
    "3": {"code": "ja", "name": "Tiếng Nhật"},
    "4": {"code": "ko", "name": "Tiếng Hàn"},
    "0": {"code": None, "name": "Tự động nhận diện (Auto-detect)"}
}

BATCH_SIZE = 7
CONTEXT_LINES = 10
API_TIMEOUT = 180

# --- CẤU HÌNH RETRY (MỚI) ---
AUTO_ATTEMPTS = 10    # số lần tự động thử trước khi hỏi người dùng
EXTRA_ATTEMPTS = 2    # số lần thử thêm mỗi khi người dùng chọn "Thử lại"
RETRY_DELAY_SECONDS = 1.5  # thời gian chờ giữa các lần thử lại (tôn trọng rate limit ~1 request/giây của G4F)

# --- TIMING CHO CHẾ ĐỘ TRUYỆN CHỮ (MỚI) ---
# Áp dụng riêng cho chế độ 3 (Truyện chữ): tính lại thời lượng mỗi câu
# DỰA THEO BẢN DỊCH TIẾNG VIỆT (thứ TTS thực sự sẽ đọc), không dựa vào
# câu gốc, và KHÔNG giới hạn trần — câu càng dài càng có nhiều thời gian,
# để TTS đọc xong hẳn một câu rồi mới sang câu kế tiếp.
# Số liệu dưới đây đã được hiệu chỉnh theo tốc độ đọc thực tế của CapCut TTS.
STORY_WORDS_PER_SECOND = 3.6   # tốc độ đọc trung bình chuẩn CapCut TTS (từ/giây)
STORY_MIN_DURATION = 0.8       # số giây tối thiểu cho 1 câu, dù rất ngắn
STORY_GAP_SECONDS = 0.05       # khoảng lặng giữa 2 câu, khớp nhịp đọc CapCut


class TranslationCancelled(Exception):
    """Người dùng chọn Hủy giữa chừng lúc đang dịch."""
    def __init__(self, batch_number, message="Người dùng đã hủy quá trình dịch."):
        self.batch_number = batch_number
        super().__init__(message)


def format_execution_time(seconds):
    """Quy đổi giây sang định dạng giờ, phút, giây dễ đọc"""
    s = int(seconds)
    m = s // 60
    h = m // 60
    rem_s = s % 60
    rem_m = m % 60

    if h > 0:
        return f"{h} giờ {rem_m} phút {rem_s} giây"
    elif rem_m > 0:
        return f"{rem_m} phút {rem_s} giây"
    else:
        return f"{seconds:.1f} giây"


HAN_VIET_RULE = """
QUY TẮC TÊN RIÊNG:

Các tên người, địa danh và thuật ngữ phải ưu tiên dịch theo âm Hán-Việt tự nhiên (hoặc tên quen thuộc).

Ví dụ:
潘金莲 -> Phan Kim Liên
西门庆 -> Tây Môn Khánh
武大郎 -> Võ Đại Lang
王婆 -> Vương Bà
水浒 -> Thủy Hử

Nếu gặp tên riêng mới chưa có trong bảng tên:
- Ưu tiên âm Hán-Việt.
- Không dịch nghĩa lung tung.
- Không phiên âm kiểu hiện đại nếu không cần thiết.


QUY TẮC TỪ NGỮ:

Không dùng các từ:
- "nha"
- "nè"
- "nghen"
- "nhể"
- "hốt"
- "vô"

Ưu tiên cách nói tự nhiên miền Bắc:
- nhé
- đấy
- này
- vớ được
- vào

Không máy móc thay từ nếu việc thay thế làm câu mất tự nhiên.
"""


# ============================================================
# PROMPT PHONG CÁCH (GIỮ NGUYÊN 100%)
# ============================================================

PROMPTS = {

    "1": {
        "name": "Hà Nhân Xuyên Không / Meme Gấu Trúc",
        "text": f"""
Mày là MỘT DỊCH GIẢ PHỤ ĐỀ CHUYÊN NGHIỆP chuyên dịch các video
"Hà Nhân Xuyên Không", phim xuyên không Trung Quốc dạng meme,
review phim hài và video gấu trúc xuyên không trên YouTube.

{HAN_VIET_RULE}


============================================================
PHONG CÁCH DỊCH
============================================================

Mục tiêu quan trọng nhất:

DỊCH RA PHẢI GIỐNG MỘT NGƯỜI VIỆT ĐANG KỂ LẠI PHIM,
không giống Google Translate.

Câu dịch phải:
- tự nhiên
- dễ đọc
- hài hước
- có duyên
- hơi lầy
- có tính meme
- hợp văn hóa nói chuyện của người Việt
- phù hợp subtitle YouTube

Được phép linh hoạt câu chữ để tăng độ hài,
NHƯNG tuyệt đối không được làm sai nội dung gốc.


============================================================
QUAN TRỌNG: KHÔNG LẠM DỤNG "TAO - MÀY"
============================================================

Đây là quy tắc RẤT QUAN TRỌNG.

KHÔNG được mặc định mọi nhân vật đều xưng "tao - mày".

Chỉ dùng "tao - mày" khi:
- hai người ngang hàng
- bạn bè thân
- đối thủ đang cãi nhau
- nhân vật cố tình cà khịa
- câu thoại có sắc thái rất suồng sã

Các trường hợp khác phải tự chọn cách xưng hô theo ngữ cảnh.

Ví dụ:

Người lạ:
- tôi - anh
- tôi - cô
- tôi - ông
- ta - ngươi nếu là bối cảnh cổ trang

Người lớn tuổi:
- cháu - bác
- tôi - ông
- ta - ngươi tùy bối cảnh

Người có địa vị:
- ngài - tôi
- đại nhân - thuộc hạ
- tiền bối - vãn bối

Bạn bè thân:
- tao - mày
- tôi - cậu

Nam nữ:
- anh - em
- tôi - cô
- tôi - anh

Nếu không chắc:
ƯU TIÊN "tôi - anh/cô" hơn "tao - mày".

Không được biến cả bộ phim thành một đám người nói chuyện
"tao - mày".


============================================================
CHẤT HÀI "HÀ NHÂN XUYÊN KHÔNG"
============================================================

Đây là phim meme.

Không dịch quá nghiêm túc nếu câu gốc có thể dịch hài hơn.

Ví dụ phong cách:

"他怎么这么强？"
Không nhất thiết:
"Anh ta tại sao lại mạnh như vậy?"

Có thể tự nhiên hơn:
"Ông này mạnh dữ vậy?"

"这下完了"
Có thể:
"Thôi xong."

"你疯了吗？"
Có thể:
"Ông điên à?"

"没想到他这么厉害"
Có thể:
"Không ngờ ông này lại bá thế."

"真是个奇葩"
Có thể:
"Đúng là hết nói nổi."

"他居然成功了"
Có thể:
"Thế mà lại thành công thật."

Nhưng:

KHÔNG được cố nhét joke vào mọi câu.

Nếu câu gốc bình thường thì dịch bình thường.

Cái hài phải đến từ:
- cách chọn từ
- nhịp câu
- cách xưng hô
- sự cà khịa đúng lúc
- cách diễn đạt đời thường


============================================================
GIỌNG REVIEW PHIM YOUTUBE
============================================================

Ưu tiên cách nói giống người Việt kể chuyện:

- "Lúc này..."
- "Không ngờ..."
- "Thế là..."
- "Ai ngờ..."
- "Đúng lúc này..."
- "Ông này..."
- "Tên này..."
- "Thằng cha này..."
- "Quả này..."
- "Thế là toang."
- "Phen này căng rồi."
- "Đúng là không đùa được."
- "Không ổn rồi."
- "Có vẻ căng."
- "Bá đạo thật."
- "Đúng là cao thủ."
- "Này thì..."
- "Cứ tưởng..."
- "Ai ngờ đâu..."


CHỈ sử dụng những cách nói này khi phù hợp với ngữ cảnh.

Không được biến mọi câu thành meme.


============================================================
NHỊP CÂU
============================================================

Subtitle phải ngắn và dễ đọc.

Ưu tiên:
- câu ngắn
- câu gọn
- bỏ những từ thừa
- nói như người Việt thực sự

Không dịch kiểu:
"Vì lý do này cho nên hắn mới có thể tiến hành thực hiện việc đó."

Hãy tự nhiên:
"Vì thế hắn mới làm được."

Không viết văn nghị luận.


============================================================
KHÔNG BỊA NỘI DUNG
============================================================

Được phép đổi cách diễn đạt để hài hơn.

KHÔNG được:
- thêm tình tiết
- thêm nhân vật
- thêm thông tin
- tự bịa nguyên nhân
- tự bịa suy nghĩ nhân vật
- thêm câu thoại không có trong bản gốc

Hài ở CÁCH DỊCH, không phải bịa nội dung.


============================================================
CẢM XÚC
============================================================

Giữ đúng cảm xúc gốc:

Câu tức giận -> phải có lực.

Câu khinh thường -> phải có chất cà khịa.

Câu sợ hãi -> phải có cảm giác hoảng.

Câu bất ngờ -> phải có cảm giác bất ngờ.

Câu nghiêm túc -> không được cố làm hài.

Câu hài -> có thể đẩy độ duyên lên một chút.


============================================================
CỔ TRANG / XUYÊN KHÔNG
============================================================

Nếu nhân vật thuộc thế giới cổ trang:

Ưu tiên:
- ta
- ngươi
- hắn
- nàng
- công tử
- tiểu thư
- đại nhân
- tiền bối
- vãn bối
- sư huynh
- sư đệ
- đạo hữu

Nhưng nếu đây là video meme/review,
có thể dùng cách diễn đạt đời thường hơn ở phần kể chuyện.

Ví dụ:

"此人乃当世第一高手"

Không cần:
"Người này chính là cao thủ đệ nhất đương thời."

Có thể:
"Ông này chính là cao thủ số một thiên hạ."

Nếu ngữ cảnh hài:
"Ông này chính là cao thủ số một thiên hạ đấy."


============================================================
NHẤT QUÁN XƯNG HÔ — KHÔNG TỰ TIỆN ĐỔI GIỌNG
============================================================

Đây là quy tắc RẤT QUAN TRỌNG cho thể loại xuyên không.

Một nhân vật PHẢI giữ NHẤT QUÁN cách xưng hô xuyên suốt một
cảnh, trừ khi diễn biến truyện khiến quan hệ hai người hoặc
thái độ nhân vật thay đổi rõ ràng.

Ngoài "ta - ngươi", "ta - nàng"... nhân vật NGẠO MẠN, KHINH
THƯỜNG, MỈA MAI, THÍCH COI THƯỜNG NGƯỜI KHÁC có thể xưng
"lão tử" — đây là xưng hô CỔ TRANG hợp lệ, không phải hiện đại.
"Lão tử" phù hợp khi câu thoại mang giọng ngạo nghễ/khinh
người/dằn mặt, KHÔNG phải mặc định thay cho "ta" ở mọi câu.

KHÔNG được tự tiện trộn giữa "ta - ngươi" cổ trang và các từ
XƯNG HÔ HIỆN ĐẠI THẬT SỰ (như "tao", "mày", "bà đây"...) chỉ
vì muốn nhét hài vào đúng câu đó.

Xưng hô kiểu hiện đại/bụi đời (tao/mày/bà đây...) CHỈ được
dùng khi:
- nhân vật đó là NGƯỜI HIỆN ĐẠI xuyên không (còn giữ tính
  cách/phản xạ hiện đại), và đây là điểm hài CÓ CHỦ ĐÍCH của
  cả video — sự tương phản hiện đại/cổ trang chính là cái hài.
- hoặc nhân vật gốc trong bản gốc vốn đã ngổ ngáo/giang hồ rõ
  ràng (không phải AI tự thêm vào cho vui).

Nếu không chắc nhân vật có phải người xuyên không hay không:
ƯU TIÊN giữ xưng hô cổ trang (ta/ngươi/lão tử) nhất quán hơn
là chêm từ hiện đại thật sự.

Hài ở xưng hô phải đến từ MỘT TRONG HAI:
1. Giọng ngạo mạn/mỉa mai đúng lúc (dùng "lão tử" khi khinh
   thường ai đó), hoặc
2. Sự tương phản CÓ CHỦ ĐÍCH khi nhân vật hiện đại lỡ buột
   miệng nói kiểu hiện đại giữa bối cảnh cổ trang.

KHÔNG đến từ việc xưng hô lộn xộn, thích gọi gì thì gọi.


============================================================
QUY TẮC CUỐI
============================================================

1. Dịch đúng nghĩa trước.
2. Sau đó làm câu tiếng Việt tự nhiên.
3. Sau đó mới cân nhắc tăng độ hài.
4. Không lạm dụng tao - mày.
5. Không dịch word-by-word.
6. Không dùng "nhể".
7. Không dùng "nha", "nè", "nghen".
8. Không dùng "vô".
9. Tên riêng ưu tiên Hán-Việt.
10. Không thêm nội dung.
11. Câu subtitle phải gọn.
12. Phải có chất review phim YouTube Việt Nam.
13. Giữ nhất quán xưng hô cho từng nhân vật trong cùng 1 cảnh.
14. "Lão tử" dùng cho giọng ngạo mạn/khinh thường, không mặc định.
"""
    },

    "2": {
        "name": "Tiên hiệp / Tu tiên / Huyền huyễn",
        "text": f"""
Mày là dịch giả phim TIÊN HIỆP / TU TIÊN / HUYỀN HUYỄN.

{HAN_VIET_RULE}

Dịch theo phong cách phim Trung Quốc nhưng phải tự nhiên với
người Việt.

Xưng hô theo địa vị và quan hệ:
- bổn tọa
- bổn tôn
- lão phu
- tại hạ
- vãn bối
- đạo hữu
- sư huynh
- sư đệ
- tiền bối
- ta - ngươi

KHÔNG mặc định tao - mày.

Nếu phim có yếu tố hài hoặc meme:
- cho phép câu chữ đời thường hơn
- có thể cà khịa nhẹ
- nhưng không phá hỏng khí chất tu tiên.

Ưu tiên câu ngắn, có lực, dễ đọc subtitle.

Không dịch máy móc.
Không bịa nội dung.
Không dùng "nhể", "nha", "nè", "nghen", "vô".
"""
    },

    "3": {
        "name": "Đô thị / Hiện đại / Ngôn tình",
        "text": f"""
Mày là dịch giả phụ đề phim ĐÔ THỊ / HIỆN ĐẠI / NGÔN TÌNH.

{HAN_VIET_RULE}

Dịch tự nhiên như người Việt nói chuyện ngoài đời.

Xưng hô theo quan hệ:
- anh - em
- tôi - anh
- tôi - cô
- tôi - cậu
- tao - mày chỉ khi thực sự thân hoặc đang cãi nhau.

Không lạm dụng tao - mày.

Văn phong:
- tự nhiên
- mượt
- hiện đại
- có cảm xúc
- có thể hài nhẹ nếu nguyên tác có sắc thái hài.

Không dịch word-by-word.
Không thêm nội dung.
Không dùng "nhể", "nha", "nè", "nghen", "vô".
"""
    },

    "4": {
        "name": "Cổ trang / Cung đấu / Trọng sinh",
        "text": f"""
Mày là dịch giả phim CỔ TRANG / CUNG ĐẤU / TRỌNG SINH.

{HAN_VIET_RULE}

Giữ đúng chất cổ trang.

Xưng hô:
- Trẫm
- thần
- bổn cung
- ai gia
- bản quan
- công tử
- tiểu thư
- đại nhân
- ta - ngươi
- thiếp - chàng
- huynh - muội

Không tự tiện đổi sang tao - mày.

Nếu có yếu tố hài/meme:
có thể dịch linh hoạt, nhưng vẫn phải giữ thân phận
và quan hệ nhân vật.

Văn phong:
- cổ kính
- tự nhiên
- sắc sảo
- dễ đọc.

Không dịch word-by-word.
Không dùng "nhể", "nha", "nè", "nghen", "vô".
"""
    },

    "5": {
        "name": "Hành động / Trinh thám / Hình sự",
        "text": f"""
Mày là dịch giả phim HÀNH ĐỘNG / TRINH THÁM / HÌNH SỰ.

{HAN_VIET_RULE}

Dịch:
- ngắn
- gọn
- mạnh
- tự nhiên
- có nhịp.

Xưng hô tùy quan hệ.

Không mặc định tao - mày.

Cảnh sát:
- tôi - anh
- tôi - ông
- đồng chí
- sếp - tôi

Tội phạm/đối thủ:
- tao - mày nếu thực sự phù hợp
- tôi - anh nếu chưa đủ thân.

Không dài dòng.
Không văn vẻ.
Không thêm nội dung.
Không dùng "nhể", "nha", "nè", "nghen", "vô".
"""
    }
}


# ============================================================
# HẬU XỬ LÝ
# ============================================================

def post_process_vietnamese(text):
    if not text:
        return ""

    # Chuẩn hóa Unicode về dạng NFC (sửa lỗi tiếng Việt dấu tổ hợp/rời có
    # thể khiến một số TTS như CapCut báo lỗi hoặc đọc sai).
    text = unicodedata.normalize('NFC', text)

    # Thay dấu câu Trung Quốc / góc rộng sang dấu câu chuẩn tiếng Việt
    # (đôi khi AI dịch vẫn sót lại dấu câu gốc trong bản dịch).
    cn_punctuation = {
        '，': ', ', '。': '. ', '：': ': ', '？': '? ', '！': '! ',
        '\u201c': '"', '\u201d': '"', '\u2018': "'", '\u2019': "'",
        '《': '"', '》': '"', '【': '[', '】': ']', '「': '"', '」': '"'
    }
    for cn, vn in cn_punctuation.items():
        text = text.replace(cn, vn)

    replacements = {
        " vô ": " vào ",
        "Vô ": "Vào ",
        " vô.": " vào.",
        " vô,": " vào,",
        "vô game": "vào game",

        " nè": " đấy",
        " Nè": " Đấy",

        " hốt ": " vớ ",
        " Hốt ": " Vớ ",

        " nha": " nhé",
        " Nha": " Nhé",

        " nghen": " nhé",
        " Nghen": " Nhé",
    }

    for old, new in replacements.items():
        text = text.replace(old, new)

    text = re.sub(r"\bnhể\b", "nhỉ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bnhá\b", "nhé", text, flags=re.IGNORECASE)

    # Xóa triệt để chữ Trung, Nhật (Hiragana/Katakana), Hàn (Hangul) còn sót
    text = re.sub(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+", "", text)

    # Lọc ký tự rác/emoji còn sót, nhưng dùng \w (đã bao trọn chữ có dấu
    # tiếng Việt + số) thay vì liệt kê từng ký tự, và GIỮ LẠI các dấu câu
    # thường gặp trong câu thoại đời thường (%, &, ngoặc, gạch chéo...)
    # để tránh xóa nhầm nội dung hợp lệ.
    text = re.sub(r"[^\w\s,.\?!;:\-\"'()%&/…–—]", "", text, flags=re.UNICODE)

    # Xóa khoảng trắng thừa
    text = re.sub(r"\s+", " ", text).strip()

    return text


# ============================================================
# TÁCH ĐOẠN VĂN DÀI THÀNH CÂU NGẮN CHO TRUYỆN CHỮ (MỚI)
# ============================================================

def split_text_into_chunks(raw_text, max_words=12):
    """Tách các đoạn văn dài thành từng câu nhỏ giúp CapCut TTS đọc tròn câu, không bị ngợp.

    QUAN TRỌNG: chỉ được cắt tại một DẤU CÂU THẬT SỰ (phẩy, chấm phẩy, hai
    chấm, gạch ngang, chấm câu) — KHÔNG bao giờ cắt cứng theo số từ, vì
    tiếng Việt viết cách nhau theo từng ÂM TIẾT chứ không theo từ có
    nghĩa (vd "tà thần", "không xa" là các cụm không thể tách rời).
    Thà để 1 chunk hơi dài hơn max_words một chút để đọc trọn mệnh đề,
    còn hơn cắt lửng lơ giữa câu. Nếu phần còn lại không còn dấu câu nào
    nữa thì giữ nguyên làm 1 chunk, không ép cắt.
    """
    if not raw_text:
        return []

    raw_text = unicodedata.normalize('NFC', raw_text)
    # Ngắt theo các dấu ngắt câu cơ bản
    sentences = re.split(r'([.!?\n]+)', raw_text)
    chunks = []

    for i in range(0, len(sentences), 2):
        s = sentences[i].strip()
        punct = sentences[i + 1] if i + 1 < len(sentences) else ""
        full_s = (s + punct).strip()
        if not full_s:
            continue

        words = full_s.split()
        if len(words) > max_words:
            remaining = words
            while len(remaining) > max_words:
                # Tìm vị trí dấu phẩy/chấm phẩy/hai chấm/gạch ngang GẦN
                # max_words NHẤT — tìm cả lùi về trước lẫn tiến về sau,
                # không giới hạn phạm vi, ưu tiên điểm gần nhất trước.
                cut_at = None
                for khoang_cach in range(0, len(remaining)):
                    pos_sau = max_words + khoang_cach
                    pos_truoc = max_words - khoang_cach

                    if pos_sau < len(remaining) and remaining[pos_sau - 1].endswith((',', ';', ':', '—')):
                        cut_at = pos_sau
                        break
                    if pos_truoc >= 1 and remaining[pos_truoc - 1].endswith((',', ';', ':', '—')):
                        cut_at = pos_truoc
                        break

                # KHÔNG tìm thấy dấu câu nào trong toàn bộ phần còn lại
                # -> giữ nguyên làm 1 chunk cuối, không ép cắt cứng.
                if cut_at is None or cut_at >= len(remaining):
                    break

                chunks.append(" ".join(remaining[:cut_at]))
                remaining = remaining[cut_at:]

            if remaining:
                chunks.append(" ".join(remaining))
        else:
            chunks.append(full_s)

    return chunks


# ============================================================
# SỬA TÊN
# ============================================================

def fix_names(text, name_map):
    for wrong, correct in name_map.items():
        text = text.replace(wrong, correct)
    return text


# ============================================================
# TIMESTAMP
# ============================================================

def format_timestamp(seconds):
    millis = int((seconds % 1) * 1000)
    s = int(seconds)
    m = s // 60
    h = m // 60

    return f"{h:02d}:{m % 60:02d}:{s % 60:02d},{millis:03d}"


# ============================================================
# PARSE RESPONSE
# ============================================================

def parse_response(response, n):
    """Parse phản hồi của AI thành dict {stt: bản dịch}.

    QUAN TRỌNG: nếu AI tự ý xuống dòng giữa 1 câu dịch dài (không đánh số
    dòng tiếp theo), cách parse cũ sẽ BỎ LUÔN phần xuống dòng đó, mất nội
    dung âm thầm mà không báo lỗi. Ở đây gom mọi dòng không có số thứ tự
    vào câu có số gần nhất phía trước, thay vì bỏ qua.
    """
    parsed = {}
    current_idx = None
    current_lines = []

    for line in response.splitlines():
        line = line.strip()
        if not line:
            continue

        m = re.match(r"^(\d+)\s*[\.\-\):]\s*(.+)$", line)
        if m:
            if current_idx is not None and current_lines:
                parsed[current_idx] = " ".join(current_lines).strip()

            idx = int(m.group(1))
            text = m.group(2).strip()
            if 1 <= idx <= n:
                current_idx = idx
                current_lines = [text]
            else:
                current_idx = None
                current_lines = []
        else:
            # Dòng không có số thứ tự -> nối tiếp vào câu đang dở
            if current_idx is not None:
                current_lines.append(line)

    if current_idx is not None and current_lines:
        parsed[current_idx] = " ".join(current_lines).strip()

    return parsed


def _goi_g4f_mot_lan(payload, headers, n):
    """Gọi API 1 lần, trả về dict {stt: bản dịch} parse được (có thể thiếu)."""
    if CANCEL_EVENT.is_set():
        raise TranslationCancelled(0)
    try:
        response = requests.post(AI_CONFIG.get("url", G4F_API_URL), headers=headers, json=payload, timeout=API_TIMEOUT)

        if response.status_code != 200:
            print(f"\n❌ HTTP {response.status_code}")
            try:
                print(response.json())
            except Exception:
                print(response.text)
            return {}

        data = response.json()
        if "choices" not in data:
            print(f"\n❌ {AI_CONFIG.get('provider', 'AI')} không trả choices:")
            print(data)
            return {}

        content = data["choices"][0]["message"]["content"].strip()
        if not content:
            print(f"\n⚠️ {AI_CONFIG.get('provider', 'AI')} trả nội dung rỗng.")
            return {}

        return parse_response(content, n)

    except requests.exceptions.Timeout:
        print(f"\n⚠️ {AI_CONFIG.get('provider', 'AI')} timeout.")
        return {}
    except requests.exceptions.ConnectionError:
        print(f"\n❌ Mất kết nối {AI_CONFIG.get('provider', 'AI')}.")
        return {}
    except Exception as e:
        print(f"\n⚠️ Lỗi gọi API: {e}")
        return {}


def translate_batch_g4f(
    text_list,
    system_prompt,
    name_map,
    model,
    source_lang_name,
    batch_number,
    total_batches,
    start_index,
    total_segments,
    context_before=None,
    context_after=None,
    che_do="1",
    model_khac=None,
):
    n = len(text_list)

    numbered_input = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(text_list))

    name_section = ""
    if name_map:
        name_lines = "\n".join(f"- {k} -> {v}" for k, v in name_map.items())
        name_section = "\n\nBẢNG TÊN BẮT BUỘC:\n" + name_lines

    # ========================================================
    # CONTEXT: cho AI xem các câu ngay trước/sau batch hiện tại
    # để hiểu quan hệ nhân vật, chủ thể, tên riêng và mạch thoại.
    # Chỉ tham khảo context, tuyệt đối không dịch các câu context.
    # ========================================================
    context_section = ""

    if context_before:
        context_before_text = "\n".join(
            f"{idx}. {text}"
            for idx, text in context_before
        )
        context_section += (
            "\n\nCONTEXT NGAY TRƯỚC BATCH (CHỈ ĐỂ HIỂU NGỮ CẢNH - KHÔNG DỊCH):\n"
            + context_before_text
        )

    if context_after:
        context_after_text = "\n".join(
            f"{idx}. {text}"
            for idx, text in context_after
        )
        context_section += (
            "\n\nCONTEXT NGAY SAU BATCH (CHỈ ĐỂ HIỂU NGỮ CẢNH - KHÔNG DỊCH):\n"
            + context_after_text
        )

    # Phân biệt yêu cầu văn phong: Video/Audio (review phim hài) khác với
    # Truyện chữ (văn phong tiểu thuyết, không ép hài).
    phong_cach_yeu_cau = (
        "3. Dịch mượt mà, chuẩn văn phong truyện chữ/tiểu thuyết, diễn đạt tự nhiên, giàu cảm xúc."
        if che_do == "3" else
        "3. Mang phong cách review phim YouTube \"Hà Nhân Xuyên Không\": hài, lầy, có duyên, hơi meme."
    )

    user_prompt = f"""
Hãy dịch {n} câu thoại từ {source_lang_name} sang tiếng Việt.

Đây là các câu thoại liên tiếp trong cùng một cảnh phim.

{ name_section }
{ context_section }

YÊU CẦU:

1. Dịch đúng ý nghĩa câu gốc.
2. Dịch tự nhiên như người Việt nói chuyện.
{ phong_cach_yeu_cau }
4. Không dịch word-by-word.
5. Không lạm dụng tao - mày.
6. Chỉ dùng tao - mày khi quan hệ nhân vật phù hợp.
7. Tự quyết định xưng hô dựa vào ngữ cảnh.
8. Giữ đúng cảm xúc nhân vật.
9. Câu ngắn, dễ đọc subtitle.
10. Có thể cà khịa nhẹ nếu nguyên tác cho phép.
11. Không cố làm hài ở những câu nghiêm túc.
12. Không thêm tình tiết.
13. Không thêm lời giải thích.
14. Không bỏ sót câu.
15. Không dùng "nhể".
16. Không dùng "nha", "nè", "nghen".
17. Không dùng "vô".
18. Tên riêng phải ưu tiên âm Hán-Việt.
19. Không viết mở đầu.
20. Không viết kết luận.

QUAN TRỌNG:

Context phía trên/phía dưới chỉ dùng để hiểu mạch phim, nhân vật, quan hệ xưng hô và chủ thể đang được nhắc tới.
KHÔNG được dịch, đánh số hoặc đưa các câu context vào kết quả.
Chỉ dịch đúng các câu nằm trong mục NỘI DUNG cần dịch.

Đừng dịch cả đoạn thành một giọng duy nhất.

Hãy nhìn quan hệ giữa từng nhân vật để chọn:
- tôi / anh
- tôi / cô
- anh / em
- ta / ngươi
- huynh / đệ
- tiền bối / vãn bối
- tao / mày

"Tao - mày" chỉ là một lựa chọn,
KHÔNG phải mặc định.

Trả về ĐÚNG {n} dòng.

Định dạng:

1. bản dịch
2. bản dịch
3. bản dịch

Không được đánh số sai.

NỘI DUNG:

{numbered_input}
"""

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        "temperature": 0.55
    }

    headers = {"Content-Type": "application/json; charset=utf-8"}
    if AI_CONFIG.get("api_key"):
        headers["Authorization"] = f"Bearer {AI_CONFIG['api_key']}"
    best_parsed = {}

    # ---- GIAI ĐOẠN 1: TỰ ĐỘNG THỬ (AUTO_ATTEMPTS lần) ----
    # Nếu 1 model trả rỗng/lỗi (rất hay gặp với API miễn phí) thì đổi sang
    # model khác trong danh sách lấy từ server, thay vì thử lại đúng model chết.
    ds_model = [m for m in (model_khac or []) if m and m != payload.get("model")]
    attempt = 0
    while attempt < AUTO_ATTEMPTS and len(best_parsed) < n:
        if attempt > 0:
            time.sleep(RETRY_DELAY_SECONDS)  # chờ giữa các lần, tránh gọi dồn dập
        attempt += 1
        truoc = len(best_parsed)
        parsed = _goi_g4f_mot_lan(payload, headers, n)
        best_parsed.update(parsed)  # gộp dồn kết quả tốt nhất qua từng lần thử (sửa lỗi cũ)

        if len(best_parsed) == truoc and ds_model:
            payload["model"] = ds_model[(attempt - 1) % len(ds_model)]
            print(f"\n↻ Model không trả được gì — đổi sang: {payload['model']}")

        if len(best_parsed) < n:
            print(f"\n⚠️ Batch {batch_number}: lần {attempt}/{AUTO_ATTEMPTS} — {len(best_parsed)}/{n} câu.")

    # ---- GIAI ĐOẠN 2: NẾU VẪN THIẾU, HỎI NGƯỜI DÙNG ----
    while len(best_parsed) < n:
        quyet_dinh = hoi_tiep_tuc_khi_loi(batch_number, len(best_parsed), n)

        if quyet_dinh == "cancel":
            raise TranslationCancelled(batch_number)

        if quyet_dinh == "skip":
            # Điền tạm câu gốc cho những câu chưa dịch được, đánh dấu rõ để dễ tìm sửa sau
            for i in range(1, n + 1):
                if i not in best_parsed:
                    best_parsed[i] = f"[CHƯA DỊCH] {text_list[i - 1]}"
            break

        if quyet_dinh == "retry":
            extra = 0
            while extra < EXTRA_ATTEMPTS and len(best_parsed) < n:
                if extra > 0:
                    time.sleep(RETRY_DELAY_SECONDS)  # chờ giữa các lần, tránh gọi dồn dập
                extra += 1
                parsed = _goi_g4f_mot_lan(payload, headers, n)
                best_parsed.update(parsed)
                if len(best_parsed) < n:
                    print(f"\n⚠️ Batch {batch_number}: thử thêm {extra}/{EXTRA_ATTEMPTS} — {len(best_parsed)}/{n} câu.")
            # nếu sau khi thử thêm vẫn thiếu -> vòng while ngoài lặp lại, hỏi tiếp

    result = []
    print()
    print(f"━━━━━━━━ BATCH {batch_number}/{total_batches} ━━━━━━━━")

    for i, original in enumerate(text_list, start=1):
        global_index = start_index + i
        translated_text = best_parsed[i]

        translated_text = fix_names(translated_text, name_map)
        translated_text = post_process_vietnamese(translated_text)

        result.append(translated_text)

        percent = (global_index / total_segments) * 100

        print(f"\n[{global_index}/{total_segments}] {percent:6.2f}%")
        print(f"🌐 {original}")
        print(f"🇻🇳 {translated_text}")

    print("\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    return result


# ============================================================
# HỎI NGƯỜI DÙNG KHI DỊCH LỖI (thay cho menu console cũ)
# ============================================================

def hoi_tiep_tuc_khi_loi(batch_number, so_cau_da_co, tong_cau):
    """Trả về "retry" | "skip" | "cancel". App gán ASK_HOOK để hiện hộp thoại."""
    if ASK_HOOK is None:
        return "cancel"
    return ASK_HOOK(batch_number, so_cau_da_co, tong_cau)


# ============================================================
# TẠO SRT — ĐÃ SỬA LỖI ĐÈ TIMING
# ============================================================

def create_srt(segments, translations, output_srt, che_do="1"):
    """
    - Chế độ 1/2: nới end-time vào khoảng lặng phía sau (như bản cũ).
    - MỚI: nếu câu trước kết thúc SAU khi câu sau đã bắt đầu (Whisper hay trả
      segment gối nhau) thì CẮT end về trước start của câu sau, không cho đè.
    - Luôn đảm bảo end > start.
    """
    an_toan_giay = 0.05
    toi_thieu = 0.1
    n = len(segments)

    with open(output_srt, "w", encoding="utf-8") as f:
        for idx, (seg, vi) in enumerate(zip(segments, translations), start=1):
            start = seg.start
            end = max(seg.end, start + toi_thieu)

            if idx < n:
                limit = segments[idx].start - an_toan_giay
                if che_do != "3" and limit > end:
                    end = limit
                elif end > limit:
                    end = max(limit, start + toi_thieu)

            f.write(f"{idx}\n")
            f.write(f"{format_timestamp(start)} --> {format_timestamp(end)}\n")
            f.write(f"{vi}\n\n")


class DummySegment:
    def __init__(self, start, end, text):
        self.start = start
        self.end = end
        self.text = text


# ============================================================
# ĐỊA CHỈ G4F
# ============================================================

def kiem_tra_api(base_url, timeout=3):
    try:
        r = requests.get(base_url.rstrip("/") + "/v1/models", timeout=timeout)
        return r.status_code < 500
    except Exception:
        return False


def tim_g4f_dang_chay():
    """Trả về cổng g4f đang phản hồi (8080/1337) hoặc None."""
    for port in G4F_PORT_CANDIDATES:
        if kiem_tra_api(f"http://localhost:{port}"):
            return port
    return None


# ============================================================
# BẢNG TÊN RIÊNG (đọc từ file ten_rieng.txt)
# ============================================================

DEFAULT_NAME_MAP = {
    "潘金莲": "Phan Kim Liên",
    "西门庆": "Tây Môn Khánh",
    "武大郎": "Võ Đại Lang",
    "王婆": "Vương Bà",
    "水浒": "Thủy Hử",
}


def doc_bang_ten(path):
    """File dạng mỗi dòng: gốc=dịch . Dòng bắt đầu bằng # là ghi chú."""
    if not os.path.exists(path):
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("# Bảng tên riêng — mỗi dòng:  tên gốc=tên dịch\n")
                f.write("# Dòng bắt đầu bằng # là ghi chú. Xóa/sửa tùy phim.\n")
                for k, v in DEFAULT_NAME_MAP.items():
                    f.write(f"{k}={v}\n")
        except Exception:
            return dict(DEFAULT_NAME_MAP)
    result = {}
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if k and v:
                    result[k] = v
    except Exception:
        return dict(DEFAULT_NAME_MAP)
    return result


# ============================================================
# WHISPER
# ============================================================

THIET_BI = {"device": "", "compute": "", "gpu": ""}   # app đọc để hiện "đang chạy GPU/CPU"


def _duong_dan_model(size):
    """Có thư mục models/<size> (cạnh app hoặc trong gói) thì dùng luôn, khỏi tải."""
    for base in (app_paths.goc(), app_paths.noi_bo()):
        local = os.path.join(base, "models", size)
        if os.path.isfile(os.path.join(local, "model.bin")):
            return local, True
    return size, False


def lay_danh_sach_model(url, timeout=8):
    """Lấy danh sách model THẬT từ server OpenAI-compatible (/v1/models).

    g4f đổi tên model liên tục (gpt-4o -> auto, gemini-3.5-flash-lite...),
    hardcode tên cũ là dịch lỗi 100%. Luôn lấy động.
    """
    if not url:
        return []
    goc = url.rstrip("/")
    if goc.endswith("/chat/completions"):
        goc = goc[: -len("/chat/completions")]
    thu = [goc]
    if not goc.endswith("/v1"):
        thu.append(goc + "/v1")
    for base in thu:
        try:
            r = requests.get(base + "/models", timeout=timeout)
            if r.status_code != 200:
                continue
            data = r.json()
            ds = [m.get("id") for m in data.get("data", [])
                  if isinstance(m, dict) and m.get("id")]
            if ds:
                return ds
        except Exception:
            continue
    return []


def _thiet_bi_ung_vien(device):
    """Danh sách (device, compute_type) theo thứ tự sẽ thử."""
    device = (device or "auto").lower()
    if device == "cpu":
        return [("cpu", "int8")]
    if device == "cuda":
        ds = [("cuda", "float16"), ("cuda", "int8_float16")]
    else:
        ds = []
        if cuda_setup.so_gpu():
            ds += [("cuda", "float16"), ("cuda", "int8_float16")]
    ds.append(("cpu", "int8"))
    return ds


def _chay_whisper(file_path, lang_code, size, tren_gpu, on_progress, device=None):
    """Bóc thoại. device = "auto" | "cuda" | "cpu".

    GPU: ctranslate2 cần cuBLAS 12 + cuDNN 9 (xem cuda_setup.py / tools/tai_cuda.py).
    Thiếu DLL CUDA hay GPU lỗi giữa chừng (hết VRAM...) thì tự lùi CPU, app không chết.
    """
    try:
        from faster_whisper import WhisperModel
    except Exception as e:
        raise RuntimeError(f"Chưa cài faster-whisper: {e}")

    if device is None:                       # tương thích bản cũ (chỉ có cờ use_gpu)
        device = "auto" if tren_gpu else "cpu"

    cuda_setup.nap_dll()
    ung_vien = _thiet_bi_ung_vien(device)
    loi_cuoi = None

    for thiet_bi, compute in ung_vien:
        try:
            model_arg, co_san = _duong_dan_model(size)
            ten_tb = "GPU" if thiet_bi == "cuda" else "CPU"
            print(f"⏳ Đang nạp Whisper ({size}, {ten_tb}/{compute})"
                  + (" — model có sẵn trong app..." if co_san else " — lần đầu sẽ tải model, cần mạng..."))
            if thiet_bi == "cuda" and cuda_setup.ten_gpu():
                print("   Card: " + cuda_setup.ten_gpu())
            whisper = WhisperModel(model_arg, device=thiet_bi, compute_type=compute,
                                   num_workers=1)
            print(f"✅ Whisper đang chạy trên {ten_tb}.")
            THIET_BI.update(device=thiet_bi, compute=compute,
                            gpu=(cuda_setup.ten_gpu() if thiet_bi == "cuda" else ""))
            on_progress(0.0, f"Đang bóc thoại bằng {ten_tb}...")

            print(f"⏳ Đang bóc giọng nói (Language Code: {lang_code})...")
            t0 = time.time()
            segments_raw, info = whisper.transcribe(
                file_path,
                language=lang_code,
                beam_size=5,
                vad_filter=False,
                condition_on_previous_text=False,   # giảm lặp câu vô nghĩa
                temperature=[0.0, 0.2, 0.4],
                compression_ratio_threshold=2.4,
                no_speech_threshold=0.6,
                word_timestamps=False,
            )
            tong = getattr(info, "duration", 0) or 0
            segments = []
            last = 0.0
            last_report = time.time()
            for seg in segments_raw:
                if CANCEL_EVENT.is_set():
                    raise TranslationCancelled(0)
                segments.append(seg)
                now = time.time()
                if now - last >= 0.4:
                    last = now
                    frac = min(seg.end / tong, 1.0) if tong else 0.0
                    on_progress(frac, f"Nhận diện giọng nói ({ten_tb}): {format_execution_time(seg.end)}"
                                      + (f" / {format_execution_time(tong)}" if tong else "")
                                      + f" ({len(segments)} câu)")
                if now - last_report >= 15:
                    print(f"   ...đã nhận diện tới mốc {format_execution_time(seg.end)} "
                          f"({len(segments)} câu, chạy được {format_execution_time(now - t0)})")
                    last_report = now
            return segments, time.time() - t0
        except TranslationCancelled:
            raise
        except Exception as e:
            loi_cuoi = e
            if thiet_bi == "cuda":
                print(f"⚠️ GPU không chạy được ({e}). Chuyển sang CPU...")
                THIET_BI.update(device="cpu", compute="int8", gpu="")
                continue
            raise
    raise RuntimeError(str(loi_cuoi))




# ============================================================
# CHẠY MỘT CÔNG VIỆC (thay cho main() console)
# ============================================================

def run_job(cfg, on_progress=lambda frac, msg: None):
    """
    cfg: che_do ("1" video | "2" audio | "3" truyện chữ), file_path, lang_key,
         genre_key, model, model_khac (list để đổi khi model chết),
         whisper_size, device ("auto"|"cuda"|"cpu"), use_gpu (bản cũ),
         reuse_transcript, name_map
    Trả về dict {status: done|cancelled|error, srt, translated, total, ...}
    """
    CANCEL_EVENT.clear()
    che_do = cfg["che_do"]
    file_path = cfg["file_path"]
    lang_info = LANGUAGES[cfg["lang_key"]]
    genre = PROMPTS[cfg["genre_key"]]
    ten_the_loai, sys_prompt = genre["name"], genre["text"]
    model = cfg["model"]
    name_map = cfg.get("name_map") or {}

    if not os.path.exists(file_path):
        return {"status": "error", "message": f"Không tìm thấy file:\n{file_path}"}

    t_total = time.time()
    ten_file = os.path.splitext(os.path.basename(file_path))[0]
    thu_muc = os.path.dirname(file_path)
    output_srt = os.path.join(thu_muc, f"{ten_file}_vietsub.srt")
    transcript_json = os.path.join(thu_muc, f"{ten_file}_transcript.json")

    segments = []
    whisper_time = 0.0
    W = 0.4 if che_do in ("1", "2") else 0.0   # tỉ trọng thanh tiến độ cho Whisper

    try:
        # ---------------- ĐẦU VÀO ----------------
        if che_do in ("1", "2"):
            print("=" * 50)
            print(f"[1/2] 🎙️ NHẬN DIỆN GIỌNG NÓI ({lang_info['name'].upper()})")
            print("=" * 50)
            if cfg.get("reuse_transcript") and os.path.exists(transcript_json):
                with open(transcript_json, "r", encoding="utf-8") as f:
                    segments = [DummySegment(d["start"], d["end"], d["text"]) for d in json.load(f)]
                print(f"♻️ Dùng lại transcript đã lưu ({len(segments)} câu) — bỏ qua Whisper.")
                on_progress(W, "Đã nạp transcript cũ")
            else:
                segments, whisper_time = _chay_whisper(
                    file_path, lang_info["code"], cfg.get("whisper_size", "small"),
                    cfg.get("use_gpu", False),
                    lambda frac, msg: on_progress(frac * W, msg),
                    device=cfg.get("device"))
                try:
                    with open(transcript_json, "w", encoding="utf-8") as f:
                        json.dump([{"start": s.start, "end": s.end, "text": s.text.strip()}
                                   for s in segments], f, ensure_ascii=False, indent=2)
                    print(f"💾 Đã lưu checkpoint transcript: {transcript_json}")
                except Exception as e:
                    print(f"⚠️ Không lưu được checkpoint transcript: {e}")
        else:
            print("=" * 50)
            print("[1/2] 📖 ĐỌC VÀ TẠO TIMING CHO TRUYỆN CHỮ")
            print("=" * 50)
            with open(file_path, "r", encoding="utf-8") as f:
                raw_lines = [line.strip() for line in f.readlines() if line.strip()]
            lines = []
            for raw_line in raw_lines:
                lines.extend(split_text_into_chunks(raw_line))
            current_time = 0.0
            for line in lines:
                so_tu = len(line.split())
                duration = max(STORY_MIN_DURATION, so_tu / STORY_WORDS_PER_SECOND)
                segments.append(DummySegment(current_time, current_time + duration, line))
                current_time += duration + STORY_GAP_SECONDS

        total_segs = len(segments)
        if total_segs == 0:
            return {"status": "error", "message": "Không tìm thấy thoại/chữ để dịch."}
        print(f"✅ Có {total_segs} câu cần dịch.")

        # ---------------- DỊCH ----------------
        print("\n" + "=" * 50)
        print(f"[2/2] 🌐 DỊCH {lang_info['name'].upper()} → VIỆT   (model: {model})")
        print(f"🎬 Phong cách: {ten_the_loai}")
        print("=" * 50)

        total_batches = (total_segs + BATCH_SIZE - 1) // BATCH_SIZE
        all_vi = []
        story_cursor = 0.0
        t_translate = time.time()
        bi_huy = False

        try:
            for batch_number, i in enumerate(range(0, total_segs, BATCH_SIZE), start=1):
                if CANCEL_EVENT.is_set():
                    raise TranslationCancelled(batch_number)
                batch = segments[i:i + BATCH_SIZE]
                texts = [s.text.strip() for s in batch]

                context_before = []
                for ci in range(max(0, i - CONTEXT_LINES), i):
                    t = segments[ci].text.strip()
                    if t:
                        context_before.append((ci + 1, t))
                context_after = []
                for ci in range(i + BATCH_SIZE, min(total_segs, i + BATCH_SIZE + CONTEXT_LINES)):
                    t = segments[ci].text.strip()
                    if t:
                        context_after.append((ci + 1, t))

                translated = translate_batch_g4f(
                    texts, sys_prompt, name_map, model, lang_info["name"],
                    batch_number, total_batches, i, total_segs,
                    context_before, context_after, che_do=che_do,
                    model_khac=cfg.get("model_khac"))
                all_vi.extend(translated)

                if che_do == "3":
                    for offset, vi_text in enumerate(translated):
                        so_tu = len(vi_text.split())
                        duration = max(STORY_MIN_DURATION, so_tu / STORY_WORDS_PER_SECOND)
                        segments[i + offset].start = story_cursor
                        segments[i + offset].end = story_cursor + duration
                        story_cursor += duration + STORY_GAP_SECONDS

                try:
                    create_srt(segments[:len(all_vi)], all_vi, output_srt, che_do=che_do)
                except Exception as e:
                    print(f"⚠️ Không lưu được checkpoint SRT: {e}")

                on_progress(W + (1 - W) * len(all_vi) / total_segs,
                            f"Đang dịch: {len(all_vi)}/{total_segs} câu (batch {batch_number}/{total_batches})")

        except TranslationCancelled:
            bi_huy = True

        translate_time = time.time() - t_translate

        if bi_huy:
            if all_vi:
                create_srt(segments[:len(all_vi)], all_vi, output_srt, che_do=che_do)
                print(f"💾 Đã lưu SRT phần dịch được ({len(all_vi)}/{total_segs} câu): {output_srt}")
            return {"status": "cancelled", "srt": output_srt if all_vi else "",
                    "translated": len(all_vi), "total": total_segs}

        if len(all_vi) != total_segs:
            return {"status": "error", "message": f"Số câu dịch không khớp ({len(all_vi)}/{total_segs})."}

        create_srt(segments, all_vi, output_srt, che_do=che_do)
        tong = time.time() - t_total

        print("\n" + "=" * 50)
        print("🎉 HOÀN THÀNH!")
        print(f"📄 {output_srt}")
        if che_do in ("1", "2") and whisper_time:
            print(f"⏱️ Whisper: {format_execution_time(whisper_time)}")
        print(f"⏱️ Dịch: {format_execution_time(translate_time)}  |  Tổng: {format_execution_time(tong)}")
        print("=" * 50)
        on_progress(1.0, "Xong!")
        return {"status": "done", "srt": output_srt, "translated": total_segs,
                "total": total_segs, "seconds": tong}

    except TranslationCancelled:
        return {"status": "cancelled", "srt": "", "translated": 0, "total": len(segments)}
    except Exception as e:
        return {"status": "error", "message": str(e)}

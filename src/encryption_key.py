"""
Docupedia Data Encryption Key Configuration.

Khóa bí mật dùng để mã hóa/giải mã dữ liệu JSON (AES-256-GCM + Base64).
Lưu ý: Không thay đổi khóa này sau khi đã có dữ liệu mã hóa, nếu không sẽ không thể giải mã dữ liệu cũ.
"""

DATA_ENCRYPTION_ENABLED = True
DATA_ENCRYPTION_KEY = "MmOktW743t2PksW8zm0z96eG64-0vNzGA3nRkB1DX7Q"

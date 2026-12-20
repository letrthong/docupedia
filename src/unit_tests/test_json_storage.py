"""
Bộ Kiểm Thử Đơn Vị (Unit Test) cho JSONStorage & File Striped Locks
Kiểm tra khả năng lưu trữ tệp JSON thread-safe, cập nhật danh sách và các hàm phụ trợ.
"""

import os
import sys
import unittest
from unittest import mock
import json
import base64
import tempfile
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.abspath(os.path.join(CURRENT_DIR, ".."))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import encryption_key
from utils.json_storage import (
    JSONStorage,
    generate_id,
    get_timestamp,
    _get_file_lock,
    _NUM_LOCK_STRIPES
)
from utils.crypto import DataDecryptionError, ENCRYPTED_ENVELOPE_FLAG, ENCRYPTED_ALG


class TestJSONStorage(unittest.TestCase):
    """Kiểm tra toàn diện module JSONStorage"""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="docupedia_test_storage_")
        self.test_file = os.path.join(self.test_dir, "test_data.json")

    def tearDown(self):
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_01_read_non_existent_file(self):
        """1. Đọc tệp không tồn tại trả về dict rỗng {} an toàn."""
        res = JSONStorage.read(os.path.join(self.test_dir, "non_existent.json"))
        self.assertEqual(res, {})

    def test_02_read_invalid_json_file(self):
        """2. Đọc tệp JSON bị hỏng (corrupted) trả về {} không gây crash."""
        with open(self.test_file, 'w', encoding='utf-8') as f:
            f.write("{invalid_json: true, broken")

        res = JSONStorage.read(self.test_file)
        self.assertEqual(res, {})

    def test_03_write_and_read_data(self):
        """3. Ghi dữ liệu vào JSON và đọc lại chính xác."""
        sample_data = {
            "title": "Tài liệu kiểm thử",
            "count": 42,
            "items": ["a", "b", "c"],
            "active": True
        }
        JSONStorage.write(self.test_file, sample_data)
        self.assertTrue(os.path.exists(self.test_file))

        loaded = JSONStorage.read(self.test_file)
        self.assertEqual(loaded, sample_data)

    def test_04_update_key(self):
        """4. Cập nhật một key cụ thể trong tệp JSON."""
        JSONStorage.write(self.test_file, {"name": "Docupedia", "version": "1.0"})
        JSONStorage.update(self.test_file, "version", "2.0")

        loaded = JSONStorage.read(self.test_file)
        self.assertEqual(loaded["version"], "2.0")
        self.assertEqual(loaded["name"], "Docupedia")

    def test_05_list_operations(self):
        """5. Kiểm tra đầy đủ các thao tác danh sách: append, find, update, delete, get."""
        # Append to list
        item1 = {"id": "doc_1", "title": "Bản nháp 1", "author": "admin"}
        item2 = {"id": "doc_2", "title": "Bản nháp 2", "author": "user1"}
        JSONStorage.append_to_list(self.test_file, "documents", item1)
        JSONStorage.append_to_list(self.test_file, "documents", item2)

        # Get list
        docs = JSONStorage.get_list(self.test_file, "documents")
        self.assertEqual(len(docs), 2)

        # Find in list by ID
        found = JSONStorage.find_in_list(self.test_file, "documents", "doc_1")
        self.assertIsNotNone(found)
        self.assertEqual(found["title"], "Bản nháp 1")

        # Find by field
        found_author = JSONStorage.find_by_field(self.test_file, "documents", "author", "user1")
        self.assertIsNotNone(found_author)
        self.assertEqual(found_author["id"], "doc_2")

        # Update in list
        updated = JSONStorage.update_in_list(
            self.test_file, "documents", "doc_1", {"title": "Bản nháp 1 (Đã sửa)"}
        )
        self.assertTrue(updated)
        found_after = JSONStorage.find_in_list(self.test_file, "documents", "doc_1")
        self.assertEqual(found_after["title"], "Bản nháp 1 (Đã sửa)")
        self.assertIn("updated_at", found_after)

        # Delete from list
        deleted = JSONStorage.delete_from_list(self.test_file, "documents", "doc_1")
        self.assertTrue(deleted)
        docs_after = JSONStorage.get_list(self.test_file, "documents")
        self.assertEqual(len(docs_after), 1)
        self.assertEqual(docs_after[0]["id"], "doc_2")

    def test_06_striped_lock_pool_and_thread_safety(self):
        """6. Kiểm tra Striped Lock Pool không bị deadlock và an toàn đa luồng."""
        lock1 = _get_file_lock("path/to/file1.json")
        lock2 = _get_file_lock("path/to/file2.json")
        self.assertIsNotNone(lock1)
        self.assertIsNotNone(lock2)
        self.assertEqual(_NUM_LOCK_STRIPES, 64)

        # Kiểm tra ghi đồng thời từ nhiều luồng
        JSONStorage.write(self.test_file, {"counter": 0, "logs": []})

        def append_worker(worker_id):
            for i in range(20):
                JSONStorage.append_to_list(
                    self.test_file,
                    "logs",
                    {"worker": worker_id, "step": i, "id": f"w_{worker_id}_{i}"}
                )

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(append_worker, wid) for wid in range(5)]
            for f in futures:
                f.result()

        logs = JSONStorage.get_list(self.test_file, "logs")
        self.assertEqual(len(logs), 100)

    def test_07_helpers_generate_id_and_timestamp(self):
        """7. Kiểm tra hàm sinh id và lấy timestamp định dạng ISO UTC."""
        doc_id = generate_id("doc")
        self.assertTrue(doc_id.startswith("doc_"))

        custom_id = generate_id()
        self.assertTrue(custom_id.isdigit())

        ts = get_timestamp()
        self.assertTrue(ts.endswith("Z"))
        self.assertIn("T", ts)

    def test_08_encrypted_write_uses_base64_and_hides_plaintext(self):
        """8. Khi bật mã hóa, dữ liệu lưu xuống đĩa ở dạng Base64 envelope và không lộ plaintext."""
        with mock.patch.object(encryption_key, "DATA_ENCRYPTION_ENABLED", True), \
             mock.patch.object(encryption_key, "DATA_ENCRYPTION_KEY", "unit-test-secret-key-2026"):
            secret_doc = {
                "id": "doc_secret_1",
                "title": "Tài liệu mật nội bộ",
                "content": "Nội dung nhạy cảm cần mã hóa 123456"
            }
            JSONStorage.write(self.test_file, secret_doc)
            self.assertTrue(JSONStorage.is_file_encrypted(self.test_file))

            # Kiểm tra nội dung raw trên đĩa
            with open(self.test_file, "r", encoding="utf-8") as f:
                raw_text = f.read()
                raw_obj = json.loads(raw_text)

            self.assertNotIn("Nội dung nhạy cảm", raw_text)
            self.assertTrue(raw_obj.get(ENCRYPTED_ENVELOPE_FLAG))
            self.assertEqual(raw_obj.get("alg"), ENCRYPTED_ALG)
            self.assertIsInstance(raw_obj.get("data"), str)

            # Kiểm tra payload là Base64 hợp lệ
            decoded = base64.b64decode(raw_obj["data"], validate=True)
            self.assertGreater(len(decoded), 12)

            # Đọc lại qua JSONStorage phải khớp hoàn toàn
            loaded = JSONStorage.read(self.test_file)
            self.assertEqual(loaded, secret_doc)

    def test_09_legacy_plaintext_read_and_auto_encrypt_on_save(self):
        """9. Tệp cũ chưa mã hóa vẫn đọc bình thường và tự động mã hóa khi lưu lại."""
        with mock.patch.object(encryption_key, "DATA_ENCRYPTION_ENABLED", True), \
             mock.patch.object(encryption_key, "DATA_ENCRYPTION_KEY", "unit-test-secret-key-2026"):
            # Giả lập tệp cũ lưu dạng plaintext thuần
            legacy_data = {"id": "doc_old", "title": "Tài liệu cũ chưa mã hóa", "version": 1}
            with open(self.test_file, "w", encoding="utf-8") as f:
                json.dump(legacy_data, f, ensure_ascii=False)

            self.assertFalse(JSONStorage.is_file_encrypted(self.test_file))

            # Đọc tệp cũ vẫn thành công
            loaded = JSONStorage.read(self.test_file)
            self.assertEqual(loaded, legacy_data)

            # Cập nhật / lưu lại -> tự động chuyển sang dạng mã hóa Base64
            JSONStorage.update(self.test_file, "version", 2)
            self.assertTrue(JSONStorage.is_file_encrypted(self.test_file))

            with open(self.test_file, "r", encoding="utf-8") as f:
                raw_text = f.read()
            self.assertNotIn("Tài liệu cũ chưa mã hóa", raw_text)

            reloaded = JSONStorage.read(self.test_file)
            self.assertEqual(reloaded["version"], 2)
            self.assertEqual(reloaded["title"], "Tài liệu cũ chưa mã hóa")

    def test_10_wrong_key_raises_decryption_error_and_disabled_mode(self):
        """10. Sai khóa sẽ báo lỗi DataDecryptionError; chế độ tắt mã hóa vẫn đọc được tệp đã mã hóa."""
        with mock.patch.object(encryption_key, "DATA_ENCRYPTION_ENABLED", True), \
             mock.patch.object(encryption_key, "DATA_ENCRYPTION_KEY", "key-A"):
            JSONStorage.write(self.test_file, {"secret": "value"})

        # Đọc bằng sai khóa phải raise DataDecryptionError
        with mock.patch.object(encryption_key, "DATA_ENCRYPTION_KEY", "key-B"):
            with self.assertRaises(DataDecryptionError):
                JSONStorage.read(self.test_file)

        # Tắt mã hóa khi ghi nhưng đúng khóa vẫn đọc được tệp cũ đã mã hóa
        with mock.patch.object(encryption_key, "DATA_ENCRYPTION_ENABLED", False), \
             mock.patch.object(encryption_key, "DATA_ENCRYPTION_KEY", "key-A"):
            self.assertEqual(JSONStorage.read(self.test_file), {"secret": "value"})

            # Khi lưu lại ở chế độ tắt mã hóa -> lưu dạng plaintext
            JSONStorage.write(self.test_file, {"plain": True})
            self.assertFalse(JSONStorage.is_file_encrypted(self.test_file))
            self.assertEqual(JSONStorage.read(self.test_file), {"plain": True})


if __name__ == "__main__":
    unittest.main()

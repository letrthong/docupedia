import json
import os
import time
from datetime import datetime
from typing import Dict, List, Any, Optional
from contextlib import contextmanager
import threading

from .crypto import (
    is_encryption_enabled,
    is_encrypted_envelope,
    encrypt_json_data,
    decrypt_json_data,
)

# Fixed-size re-entrant lock stripe pool for thread safety with O(1) constant memory usage
_NUM_LOCK_STRIPES = 64
_lock_stripes = [threading.RLock() for _ in range(_NUM_LOCK_STRIPES)]


def _get_file_lock(filepath: str) -> threading.RLock:
    """Get striped lock based on filepath hash (thread-safe with zero memory growth)"""
    index = abs(hash(filepath)) % _NUM_LOCK_STRIPES
    return _lock_stripes[index]


class JSONStorage:
    """Thread-safe JSON file storage"""
    
    @staticmethod
    @contextmanager
    def file_lock(filepath: str):
        """Context manager for file locking"""
        lock = _get_file_lock(filepath)
        lock.acquire()
        try:
            yield
        finally:
            lock.release()
    
    @classmethod
    def is_file_encrypted(cls, filepath: str) -> bool:
        """Check whether an existing JSON file on disk is stored in encrypted format."""
        with cls.file_lock(filepath):
            if not os.path.exists(filepath):
                return False
            try:
                with open(filepath, 'r', encoding='utf-8') as f:
                    raw_data = json.load(f)
                return is_encrypted_envelope(raw_data)
            except (json.JSONDecodeError, FileNotFoundError):
                return False

    @classmethod
    def read(cls, filepath: str) -> Dict:
        """Read JSON file with lock. Automatically decrypts encrypted files and stays backward-compatible with plaintext JSON."""
        dirpath = os.path.dirname(filepath)
        if dirpath:
            os.makedirs(dirpath, exist_ok=True)
        
        with cls.file_lock(filepath):
            if not os.path.exists(filepath):
                return {}
            try:
                with open(filepath, 'r', encoding='utf-8') as f:
                    raw_data = json.load(f)
            except (json.JSONDecodeError, FileNotFoundError):
                return {}

            if is_encrypted_envelope(raw_data):
                return decrypt_json_data(raw_data)
            return raw_data
    
    @classmethod
    def write(cls, filepath: str, data: Dict) -> None:
        """Write JSON file with lock. Encrypts and Base64-encodes data when encryption is enabled."""
        dirpath = os.path.dirname(filepath)
        if dirpath:
            os.makedirs(dirpath, exist_ok=True)

        payload = encrypt_json_data(data) if is_encryption_enabled() else data
        
        with cls.file_lock(filepath):
            tmp_path = f"{filepath}.tmp.{os.getpid()}.{threading.get_ident()}"
            try:
                with open(tmp_path, 'w', encoding='utf-8') as f:
                    json.dump(payload, f, indent=2, ensure_ascii=False)
                os.replace(tmp_path, filepath)
            finally:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
    
    @classmethod
    def update(cls, filepath: str, key: str, value: Any) -> None:
        """Update specific key in JSON file"""
        with cls.file_lock(filepath):
            data = cls.read(filepath)
            data[key] = value
            cls.write(filepath, data)
    
    @classmethod
    def append_to_list(cls, filepath: str, list_key: str, item: Dict) -> None:
        """Append item to a list in JSON file"""
        with cls.file_lock(filepath):
            data = cls.read(filepath)
            if list_key not in data:
                data[list_key] = []
            data[list_key].append(item)
            cls.write(filepath, data)
    
    @classmethod
    def update_in_list(cls, filepath: str, list_key: str, 
                       item_id: str, updates: Dict, id_field: str = 'id') -> bool:
        """Update item in a list by ID"""
        with cls.file_lock(filepath):
            data = cls.read(filepath)
            if list_key not in data:
                return False
            
            for i, item in enumerate(data[list_key]):
                if item.get(id_field) == item_id:
                    data[list_key][i].update(updates)
                    data[list_key][i]['updated_at'] = get_timestamp()
                    cls.write(filepath, data)
                    return True
            return False
    
    @classmethod
    def delete_from_list(cls, filepath: str, list_key: str, 
                         item_id: str, id_field: str = 'id') -> bool:
        """Delete item from a list by ID"""
        with cls.file_lock(filepath):
            data = cls.read(filepath)
            if list_key not in data:
                return False
            
            original_length = len(data[list_key])
            data[list_key] = [item for item in data[list_key] 
                              if item.get(id_field) != item_id]
            
            if len(data[list_key]) < original_length:
                cls.write(filepath, data)
                return True
            return False
    
    @classmethod
    def find_in_list(cls, filepath: str, list_key: str, 
                     item_id: str, id_field: str = 'id') -> Optional[Dict]:
        """Find item in a list by ID"""
        data = cls.read(filepath)
        if list_key not in data:
            return None
        
        for item in data[list_key]:
            if item.get(id_field) == item_id:
                return item
        return None
    
    @classmethod
    def find_by_field(cls, filepath: str, list_key: str, 
                      field: str, value: Any) -> Optional[Dict]:
        """Find item in a list by any field"""
        data = cls.read(filepath)
        if list_key not in data:
            return None
        
        for item in data[list_key]:
            if item.get(field) == value:
                return item
        return None
    
    @classmethod
    def get_list(cls, filepath: str, list_key: str) -> List[Dict]:
        """Get all items in a list"""
        data = cls.read(filepath)
        return data.get(list_key, [])


def generate_id(prefix: str = '') -> str:
    """Generate unique ID with timestamp"""
    timestamp = int(time.time() * 1000)
    return f"{prefix}_{timestamp}" if prefix else str(timestamp)


def get_timestamp() -> str:
    """Get current UTC timestamp in ISO format"""
    return datetime.utcnow().isoformat() + 'Z'

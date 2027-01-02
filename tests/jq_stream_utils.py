import asyncio
import pytest
import time
import os
import tempfile
import json as stdlib_json
from jonq.json_utils import dumps, loads
from jonq.stream_utils import (
    iter_json_array_chunks,
    iter_json_array_chunks_async,
    process_json_streaming,
    process_json_streaming_async,
)

class TestJsonOptimization:
    @pytest.fixture
    def test_data(self):
        """Create test data of various sizes"""
        return {
            "small": [{"id": i, "name": f"Item {i}"} for i in range(10)],
            "medium": [{"id": i, "name": f"Item {i}", "nested": {"values": list(range(20))}} for i in range(100)],
            "large": [{"id": i, "name": f"Item {i}", "nested": {"values": list(range(50))}} for i in range(1000)]
        }
    
    def test_json_correctness(self, test_data):
        for name, data in test_data.items():
            serialized = dumps(data)
            deserialized = loads(serialized)
            
            assert deserialized == data, f"Data corruption in {name} dataset"
            
            stdlib_serialized = stdlib_json.dumps(data)
            stdlib_deserialized = stdlib_json.loads(stdlib_serialized)
            
            assert deserialized == stdlib_deserialized, f"Output differs from stdlib in {name} dataset"
    
    def test_json_performance(self, test_data):
        data = test_data["large"]
        start = time.time()
        for _ in range(50):
            dumps(data)
        custom_dumps_time = time.time() - start
        
        start = time.time()
        for _ in range(50):
            stdlib_json.dumps(data)
        stdlib_dumps_time = time.time() - start
        
        serialized = dumps(data)
        stdlib_serialized = stdlib_json.dumps(data)
        
        start = time.time()
        for _ in range(50):
            loads(serialized)
        custom_loads_time = time.time() - start
        
        start = time.time()
        for _ in range(50):
            stdlib_json.loads(stdlib_serialized)
        stdlib_loads_time = time.time() - start
        
        print("\nJSON Performance Results:")
        print(f"  Serialization   - Custom: {custom_dumps_time:.4f}s, Stdlib: {stdlib_dumps_time:.4f}s")
        print(f"  Deserialization - Custom: {custom_loads_time:.4f}s, Stdlib: {stdlib_loads_time:.4f}s")
        
        using_orjson = custom_dumps_time < stdlib_dumps_time * 0.7
        print(f"  Using orjson: {'Yes' if using_orjson else 'No (fallback to stdlib)'}")
    
    def test_stream_utils_integration(self, test_data):
        with tempfile.NamedTemporaryFile(mode='w+', suffix='.json', delete=False) as temp_file:
            temp_file.write(dumps(test_data["medium"]))
            temp_path = temp_file.name
            
        try:
            def process_chunk(chunk_file):
                with open(chunk_file, 'r') as f:
                    data = loads(f.read())
                    for item in data:
                        item["id"] *= 2
                    return dumps(data)
            
            result = process_json_streaming(temp_path, process_chunk, chunk_size=20)
            
            processed_data = loads(result)
            assert len(processed_data) == len(test_data["medium"])
            assert processed_data[0]["id"] == test_data["medium"][0]["id"] * 2
            
        finally:
            os.unlink(temp_path)

    def test_iter_json_array_chunks_in_memory(self, test_data):
        with tempfile.NamedTemporaryFile(mode='w+', suffix='.json', delete=False) as temp_file:
            temp_file.write(dumps(test_data["medium"]))
            temp_path = temp_file.name

        try:
            chunks = list(iter_json_array_chunks(temp_path, chunk_size=20))
            assert len(chunks) == 5
            first_chunk = loads(chunks[0])
            assert len(first_chunk) == 20
            assert first_chunk[0]["id"] == 0
        finally:
            os.unlink(temp_path)

    def test_stream_utils_integration_async(self, test_data):
        with tempfile.NamedTemporaryFile(mode='w+', suffix='.json', delete=False) as temp_file:
            temp_file.write(dumps(test_data["medium"]))
            temp_path = temp_file.name
            
        try:
            async def process_chunk_async(chunk_file):
                def _read_file():
                    with open(chunk_file, 'r', encoding='utf-8') as f:
                        return f.read()

                data = loads(await asyncio.to_thread(_read_file))
                for item in data:
                    item["id"] *= 2
                return dumps(data)
            
            result = asyncio.run(
                process_json_streaming_async(temp_path, process_chunk_async, chunk_size=20)
            )
            
            processed_data = loads(result)
            assert len(processed_data) == len(test_data["medium"])
            assert processed_data[0]["id"] == test_data["medium"][0]["id"] * 2
            
        finally:
            os.unlink(temp_path)

    def test_iter_json_array_chunks_async_in_memory(self, test_data):
        with tempfile.NamedTemporaryFile(mode='w+', suffix='.json', delete=False) as temp_file:
            temp_file.write(dumps(test_data["medium"]))
            temp_path = temp_file.name

        try:
            async def collect_chunks():
                return [
                    chunk async for chunk in iter_json_array_chunks_async(temp_path, chunk_size=20)
                ]

            chunks = asyncio.run(collect_chunks())
            assert len(chunks) == 5
            first_chunk = loads(chunks[0])
            assert len(first_chunk) == 20
            assert first_chunk[0]["id"] == 0
        finally:
            os.unlink(temp_path)
    
    def test_unicode_handling(self):
        data = {
            "text": "Hello, 世界! 🌍 привет",
            "special_chars": "\n\t\b\f\r\"\\/"
        }
        
        serialized = dumps(data)
        deserialized = loads(serialized)
        
        assert deserialized == data

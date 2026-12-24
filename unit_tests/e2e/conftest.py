import pytest
import tempfile
import os
from unittest.mock import Mock

@pytest.fixture
def temp_db_path():
    fd, path = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    yield path
    os.unlink(path)
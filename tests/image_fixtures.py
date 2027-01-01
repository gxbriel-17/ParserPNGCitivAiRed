from io import BytesIO
from PIL import Image

_buffer = BytesIO()
Image.new("RGB", (2, 2), "white").save(_buffer, format="PNG")
PNG = _buffer.getvalue()

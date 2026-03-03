from io import BytesIO
import base64
from PIL import Image


def image_to_base64_string(image: Image.Image, format: str = "PNG") -> str:
    """
    Converts a PIL Image object to a base64 encoded string.

    Args:
        image: The PIL Image object.
        format: The image format to use (e.g., "PNG", "JPEG").
    """
    buffered = BytesIO()
    image.save(buffered, format=format)
    return base64.b64encode(buffered.getvalue()).decode("utf-8")

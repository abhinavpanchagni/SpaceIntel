import uuid


def make_point_id(user_id: str, filename: str, page_number: int, chunk_index: int) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{user_id}/{filename}/{page_number}/{chunk_index}"))

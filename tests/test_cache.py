from db.cache_repo import CacheRepository


def test_build_key_is_order_and_duplicate_independent():
    k1 = CacheRepository.build_key(["python", "async", "crawler", "python"])
    k2 = CacheRepository.build_key(["crawler", "python", "async"])
    assert k1 == k2
    assert k1 == "async crawler python"


def test_build_key_empty():
    assert CacheRepository.build_key([]) == ""
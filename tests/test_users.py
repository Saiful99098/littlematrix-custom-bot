"""Expiry choice save/load + Auto Live on/off tests."""


def test_upsert_user_defaults(db):
    db.upsert_user(111, 111, "testuser")
    user = db.get_user(111)
    assert user["expiry_minutes"] == 3  # default until chosen
    assert user["auto_live"] is True
    assert user["chat_id"] == 111


def test_set_expiry_3_and_5(db):
    db.upsert_user(111, 111)
    db.set_expiry(111, 5)
    assert db.get_user(111)["expiry_minutes"] == 5
    db.set_expiry(111, 3)
    assert db.get_user(111)["expiry_minutes"] == 3


def test_set_expiry_rejects_other_values(db):
    db.upsert_user(111, 111)
    try:
        db.set_expiry(111, 1)
    except ValueError:
        pass
    else:
        raise AssertionError("expiry 1 should be rejected")
    assert db.get_user(111)["expiry_minutes"] == 3


def test_upsert_never_resets_expiry_or_auto_live(db):
    db.upsert_user(111, 111)
    db.set_expiry(111, 5)
    db.set_auto_live(111, False)
    db.upsert_user(111, 999, "newname")  # re-/start: chat refresh only
    user = db.get_user(111)
    assert user["expiry_minutes"] == 5
    assert user["auto_live"] is False
    assert user["chat_id"] == 999


def test_stop_and_resume(db):
    db.upsert_user(111, 111)
    db.set_auto_live(111, False)
    assert db.get_user(111)["auto_live"] is False
    assert db.active_users() == []
    db.set_auto_live(111, True)
    assert len(db.active_users()) == 1


def test_active_users_filtered_by_expiry(db):
    db.upsert_user(111, 111)
    db.upsert_user(222, 222)
    db.set_expiry(222, 5)
    assert [u["user_id"] for u in db.active_users(3)] == [111]
    assert [u["user_id"] for u in db.active_users(5)] == [222]
    assert len(db.active_users()) == 2


def test_unknown_user_is_none(db):
    assert db.get_user(999) is None

from teaching_learning.seed import SEED_INVITE_CODE, seed_credentials


def test_seed_credentials_are_stable_and_documented() -> None:
    credentials = seed_credentials()
    assert credentials["teacher"]["username"] == "mvp_teacher"
    assert credentials["student"]["username"] == "mvp_student"
    assert credentials["invite_code"] == SEED_INVITE_CODE
    assert len(credentials["teacher"]["password"]) >= 12
    assert len(credentials["student"]["password"]) >= 12

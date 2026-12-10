import io
import os
from pathlib import Path

import numpy as np
import pydicom
import pytest
from pydicom.dataset import FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid

from src.backend import storage, users
from src.backend.storage import StorageError
from src.backend.users import ADMIN, REGISTRAR, REVIEWER, PermissionDenied
from src.imaging import cine
from src.imaging.dicom_loader import load_dicom

ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = Path(os.environ.get("SUNNYBROOK_DATA", ROOT / "data"))
REAL_DICOMS = sorted(DATA_ROOT.glob("*/*/TrainingDataDICOM/SC-HF-I-01/DICOM/*.dcm"))[:20]

ORIENTATION = [-0.105, 0.346, -0.932, -0.733, -0.660, -0.163]


class FakeSnapshot:
    def __init__(self, data):
        self.exists = data is not None
        self._data = data

    def to_dict(self):
        return None if self._data is None else dict(self._data)


class ReadOnlyRef:
    def __init__(self, docs, doc_id):
        self.docs = docs
        self.doc_id = doc_id

    def get(self):
        return FakeSnapshot(self.docs.get(self.doc_id))

    def __getattr__(self, name):
        # 저장 모듈은 Firestore에 쓰지 않아야 한다. (set/create/update 등 호출 시 실패)
        raise AssertionError(f"Firestore 쓰기 호출: {name}")


class FakeDB:
    """역할 확인(users.require_role)만 하는 가짜 Firestore."""

    def __init__(self):
        self.users = {
            "boss": {"role": ADMIN},
            "reg": {"role": REGISTRAR},
            "rev": {"role": REVIEWER},
            "odd": {"role": "superuser"},
        }

    def collection(self, name):
        assert name == users.USERS_COLLECTION
        return self

    def document(self, doc_id):
        return ReadOnlyRef(self.users, doc_id)


def dicom_bytes(*, depth=-10.0, trigger=20.0, instance=1, series=1, value=100,
                frames=1, samples=1, pixels=True, geometry=True, uid=None):
    """메모리에서 만든 작은 MR DICOM 파일 내용."""

    ds = pydicom.Dataset()
    ds.file_meta = FileMetaDataset()
    ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds.file_meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.4"
    ds.file_meta.MediaStorageSOPInstanceUID = uid or generate_uid()
    ds.SOPClassUID = ds.file_meta.MediaStorageSOPClassUID
    ds.SOPInstanceUID = ds.file_meta.MediaStorageSOPInstanceUID
    ds.Modality = "MR"
    if geometry:
        ds.ImageOrientationPatient = ORIENTATION
        ds.ImagePositionPatient = list(cine._normal(ORIENTATION) * depth)
    ds.TriggerTime = trigger
    ds.InstanceNumber = instance
    ds.SeriesNumber = series
    ds.PixelSpacing = [1.5, 1.5]
    ds.Rows = ds.Columns = 8
    ds.SamplesPerPixel = samples
    ds.PhotometricInterpretation = "MONOCHROME2" if samples == 1 else "RGB"
    if samples > 1:
        ds.PlanarConfiguration = 0
    ds.BitsAllocated = ds.BitsStored = 16 if samples == 1 else 8
    ds.HighBit = ds.BitsStored - 1
    ds.PixelRepresentation = 0
    if frames > 1:
        ds.NumberOfFrames = frames
    if pixels:
        dtype = np.uint16 if samples == 1 else np.uint8
        shape = (frames, 8, 8, samples)
        data = np.full(shape, value, dtype)
        ds.PixelData = data.tobytes()
    buffer = io.BytesIO()
    ds.save_as(buffer, enforce_file_format=True)
    return buffer.getvalue()


@pytest.fixture
def train_dir(tmp_path):
    path = tmp_path / "Part3" / "Part3" / "TrainingDataDICOM"
    path.mkdir(parents=True)
    return path


def save(train_dir, files, *, actor="reg", case_id="NEW-01", db=None):
    return storage.save_case_dicoms(
        actor, case_id, files, train_dir=train_dir, db=db or FakeDB()
    )


def leftovers(train_dir):
    """train_dir 상위 폴더에 남은 임시 업로드 폴더."""

    return [p for p in train_dir.parent.iterdir() if p.name.startswith(".upload-")]


def test_saves_new_case_in_viewer_layout(train_dir):
    files = [
        ("b.dcm", dicom_bytes(instance=2, trigger=60.0, value=200)),
        ("a.dcm", dicom_bytes(instance=1, trigger=20.0, value=100)),
        ("c.dcm", dicom_bytes(instance=3, depth=-20.0, value=300)),
    ]
    saved = save(train_dir, files)

    folder = train_dir / "NEW-01" / "DICOM"
    assert saved == [folder / "UP-00001.dcm", folder / "UP-00002.dcm", folder / "UP-00003.dcm"]
    assert all(path.is_file() for path in saved)
    # 사용자 파일 이름이 아니라 InstanceNumber 순으로 새 이름을 붙인다.
    assert saved[0].read_bytes() == files[1][1]
    assert saved[1].read_bytes() == files[0][1]
    assert leftovers(train_dir) == []

    # 기존 뷰어·cine 모듈이 그대로 읽을 수 있어야 한다.
    image, meta = load_dicom(saved[0])
    assert image.shape == (8, 8) and meta["modality"] == "MR"
    series = cine.group_case_cine(train_dir, "NEW-01")
    assert cine.series_shape(series) == (2, 2)


def test_admin_can_save_and_others_cannot(train_dir):
    assert len(save(train_dir, [("x.dcm", dicom_bytes())], actor="boss")) == 1

    for actor in ("rev", "odd", "nobody"):
        with pytest.raises(PermissionDenied):
            save(train_dir, [("x.dcm", dicom_bytes())], actor=actor, case_id="OTHER")
    assert not (train_dir / "OTHER").exists()


@pytest.mark.parametrize(
    "case_id",
    ["../escape", "a/b", "..", "", " ", "/abs", "a\\b", "-start", "x" * 65, None],
)
def test_rejects_bad_case_ids(train_dir, case_id):
    with pytest.raises(StorageError, match="케이스 ID"):
        save(train_dir, [("x.dcm", dicom_bytes())], case_id=case_id)
    assert list(train_dir.iterdir()) == []


def test_case_id_is_trimmed(train_dir):
    saved = save(train_dir, [("x.dcm", dicom_bytes())], case_id="  NEW-02 ")
    assert saved[0].parent == train_dir / "NEW-02" / "DICOM"


def test_user_file_names_are_never_used(train_dir, tmp_path):
    files = [
        ("../../evil.dcm", dicom_bytes()),
        ("/etc/passwd", dicom_bytes()),
        ("..\\..\\win.dcm", dicom_bytes()),
        ("UP-00001.dcm", dicom_bytes()),
    ]
    saved = save(train_dir, files)

    assert [p.name for p in saved] == [f"UP-0000{i}.dcm" for i in range(1, 5)]
    assert not (tmp_path / "evil.dcm").exists()
    assert sorted(p.name for p in (train_dir / "NEW-01" / "DICOM").iterdir()) == [
        p.name for p in saved
    ]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "비어 있습니다"),
        (b"not a dicom file at all" * 10, "DICOM 파일이 아닙니다"),
        # 머리말만 DICOM이고 내용이 깨진 파일 (pydicom이 관대하게 읽어도 영상이 없어 거절)
        (b"\0" * 128 + b"DICM" + b"\xff" * 20, "'bad.dcm'"),
        ("문자열", "읽지 못했습니다"),
    ],
)
@pytest.mark.filterwarnings("ignore::UserWarning")  # 깨진 파일을 읽을 때 pydicom 경고
def test_rejects_non_dicom(train_dir, data, message):
    with pytest.raises(StorageError, match=message):
        save(train_dir, [("ok.dcm", dicom_bytes()), ("bad.dcm", data)])
    assert list(train_dir.iterdir()) == []


def test_rejects_non_2d_or_missing_pixels(train_dir):
    cases = [
        (dicom_bytes(pixels=False), "픽셀 데이터"),
        (dicom_bytes(frames=3), "2차원"),
        (dicom_bytes(samples=3), "2차원"),
        (dicom_bytes(geometry=False), "방향·위치"),
    ]
    for data, message in cases:
        with pytest.raises(StorageError, match=message):
            save(train_dir, [("ok.dcm", dicom_bytes()), ("bad.dcm", data)])
    assert list(train_dir.iterdir()) == []
    assert leftovers(train_dir) == []


def test_error_message_shows_short_original_name(train_dir):
    with pytest.raises(StorageError) as info:
        save(train_dir, [("../../folder/" + "긴이름" * 40 + ".dcm", b"junk")])
    shown = str(info.value).split("'")[1]
    # 폴더 부분은 떼고, 긴 이름은 줄여서 보여 준다.
    assert shown.startswith("긴이름") and shown.endswith("...")
    assert len(shown) == storage._SHOWN_NAME_LENGTH


def test_size_and_count_limits(train_dir, monkeypatch):
    monkeypatch.setattr(storage, "MAX_FILE_BYTES", 1000)
    big = dicom_bytes()
    big = big + b"\0" * (1001 - len(big)) if len(big) <= 1000 else big
    with pytest.raises(StorageError, match="너무 큽니다"):
        save(train_dir, [("big.dcm", big)])

    monkeypatch.setattr(storage, "MAX_FILE_BYTES", 20 * 1024 * 1024)
    monkeypatch.setattr(storage, "MAX_FILES", 2)
    with pytest.raises(StorageError, match="2개까지"):
        save(train_dir, [("x.dcm", dicom_bytes())] * 3)

    with pytest.raises(StorageError, match="선택하세요"):
        save(train_dir, [])
    with pytest.raises(StorageError, match="올바르지 않습니다"):
        save(train_dir, [b"only bytes"])
    assert list(train_dir.iterdir()) == []


def test_default_limits():
    assert storage.MAX_FILE_BYTES == 20 * 1024 * 1024
    assert storage.MAX_FILES == 500


def test_rejects_duplicate_image_in_one_upload(train_dir):
    uid = generate_uid()
    with pytest.raises(StorageError, match="같은 영상"):
        save(train_dir, [("a.dcm", dicom_bytes(uid=uid)), ("b.dcm", dicom_bytes(uid=uid))])
    assert list(train_dir.iterdir()) == []


def test_adds_to_existing_case_without_overwriting(train_dir):
    folder = train_dir / "SC-HF-I-01" / "DICOM"
    folder.mkdir(parents=True)
    original = folder / "IM-0001-0001.dcm"
    original.write_bytes(b"original")
    (folder / "UP-00007.dcm").write_bytes(b"earlier upload")

    saved = save(train_dir, [("a.dcm", dicom_bytes()), ("b.dcm", dicom_bytes())], case_id="SC-HF-I-01")

    assert [p.name for p in saved] == ["UP-00008.dcm", "UP-00009.dcm"]
    assert original.read_bytes() == b"original"
    assert (folder / "UP-00007.dcm").read_bytes() == b"earlier upload"
    assert leftovers(train_dir) == []


def test_name_clash_while_moving_rolls_back(train_dir, monkeypatch):
    folder = train_dir / "CASE" / "DICOM"
    folder.mkdir(parents=True)
    # 번호 계산 뒤 다른 업로드가 같은 이름을 먼저 만든 상황을 흉내 낸다.
    monkeypatch.setattr(storage, "_next_upload_number", lambda _: 1)
    (folder / "UP-00002.dcm").write_bytes(b"other upload")

    with pytest.raises(StorageError, match="이미 있습니다"):
        save(train_dir, [("a.dcm", dicom_bytes()), ("b.dcm", dicom_bytes())], case_id="CASE")

    # 먼저 옮긴 UP-00001도 되돌려 일부만 남지 않는다. 다른 파일은 그대로.
    assert sorted(p.name for p in folder.iterdir()) == ["UP-00002.dcm"]
    assert (folder / "UP-00002.dcm").read_bytes() == b"other upload"
    assert leftovers(train_dir) == []


def test_write_failure_leaves_nothing(train_dir, monkeypatch):
    calls = {"n": 0}
    real_write = Path.write_bytes

    def flaky_write(self, data):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full")
        return real_write(self, data)

    monkeypatch.setattr(Path, "write_bytes", flaky_write)
    with pytest.raises(StorageError, match="저장하지 못했습니다"):
        save(train_dir, [("a.dcm", dicom_bytes()), ("b.dcm", dicom_bytes())])
    assert list(train_dir.iterdir()) == []
    assert leftovers(train_dir) == []


def test_symlink_case_dir_outside_is_refused(train_dir, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, train_dir / "LINKED")

    with pytest.raises(StorageError, match="밖"):
        save(train_dir, [("a.dcm", dicom_bytes())], case_id="LINKED")
    assert list(outside.iterdir()) == []


def test_case_path_that_is_a_file_is_refused(train_dir):
    (train_dir / "FILECASE").write_bytes(b"x")
    with pytest.raises(StorageError, match="케이스 폴더"):
        save(train_dir, [("a.dcm", dicom_bytes())], case_id="FILECASE")
    assert (train_dir / "FILECASE").read_bytes() == b"x"


def test_creates_missing_train_dir(tmp_path):
    train_dir = tmp_path / "fresh" / "TrainingDataDICOM"
    saved = save(train_dir, [("a.dcm", dicom_bytes())])
    assert saved == [train_dir / "NEW-01" / "DICOM" / "UP-00001.dcm"]


def test_case_dicom_dir(train_dir):
    assert storage.case_dicom_dir(train_dir, "SC-HF-I-01") == train_dir / "SC-HF-I-01" / "DICOM"
    with pytest.raises(StorageError):
        storage.case_dicom_dir(train_dir, "../x")


@pytest.mark.skipif(not REAL_DICOMS, reason="data/에 Sunnybrook DICOM이 없음")
@pytest.mark.filterwarnings("ignore")
def test_real_sunnybrook_files_are_accepted(train_dir):
    files = [(path.name, path.read_bytes()) for path in REAL_DICOMS]
    saved = save(train_dir, files, case_id="COPY-01")

    assert len(saved) == len(files)
    series = cine.group_case_cine(train_dir, "COPY-01")
    assert cine.series_shape(series) == (1, 20)  # 원본 파일 1~20은 단면 1의 위상 20개


# ── 기존 케이스에 보완 영상 추가 (add_case_images) ──

def add(train_dir, files, *, status="revision", actor="reg", case_id="SC-HF-I-01"):
    case = {"case_id": case_id, "status": status, "assignee": "rev"}
    return storage.add_case_images(actor, case, files, train_dir=train_dir, db=FakeDB())


def existing_case(train_dir, case_id="SC-HF-I-01"):
    folder = train_dir / case_id / "DICOM"
    folder.mkdir(parents=True)
    (folder / "UP-00003.dcm").write_bytes(b"earlier upload")
    return folder


@pytest.mark.parametrize("status", ["received", "revision", None])
def test_add_images_to_received_or_revision_case(train_dir, status):
    folder = existing_case(train_dir)

    saved = add(train_dir, [("a.dcm", dicom_bytes()), ("b.dcm", dicom_bytes())], status=status)

    assert saved == [folder / "UP-00004.dcm", folder / "UP-00005.dcm"]
    assert (folder / "UP-00003.dcm").read_bytes() == b"earlier upload"
    assert leftovers(train_dir) == []


@pytest.mark.parametrize("status", ["assigned", "in_review", "completed"])
def test_add_images_refused_while_reviewing_or_done(train_dir, status):
    folder = existing_case(train_dir)

    with pytest.raises(StorageError, match="검토가 진행 중이거나 끝난 케이스"):
        add(train_dir, [("a.dcm", dicom_bytes())], status=status)
    assert [p.name for p in folder.iterdir()] == ["UP-00003.dcm"]


def test_add_images_needs_existing_case_folder(train_dir):
    with pytest.raises(StorageError, match="영상 폴더가 없습니다"):
        add(train_dir, [("a.dcm", dicom_bytes())])
    assert not (train_dir / "SC-HF-I-01").exists()


def test_add_images_role_check(train_dir):
    existing_case(train_dir)
    assert len(add(train_dir, [("a.dcm", dicom_bytes())], actor="boss")) == 1
    for actor in ("rev", "odd", "nobody"):
        with pytest.raises(PermissionDenied):
            # 역할 확인이 먼저라 상태·폴더 정보를 알려 주지 않는다
            add(train_dir, [("a.dcm", dicom_bytes())], actor=actor, status="completed")


def test_add_images_checks_files_and_case_id(train_dir):
    existing_case(train_dir)
    with pytest.raises(StorageError, match="DICOM 파일이 아닙니다"):
        add(train_dir, [("bad.dcm", b"not dicom")])
    with pytest.raises(StorageError):
        add(train_dir, [("a.dcm", dicom_bytes())], case_id="../SC-HF-I-01")

"""등록 담당자가 올린 케이스 DICOM 영상을 서버 data/에 저장하는 모듈.

과제 요구사항 "영상 저장 · 검색 · 조회"의 저장 부분이다.
케이스 문서(Firestore)는 cases.register_case가 만들고, 이 모듈은 영상 파일만 저장한다.

저장 위치는 기존 뷰어가 읽는 구조와 같다.
    <train_dir>/<케이스 ID>/DICOM/<파일>.dcm
    (train_dir 예: data/Sunnybrook Cardiac MR Database DICOMPart3/.../TrainingDataDICOM)

안전 규칙
- 등록 담당자와 관리자만 저장할 수 있다.
- 파일을 하나라도 저장하기 전에 전부 검사한다. (DICOM 여부, 2D 영상, 크기, 개수)
- 사용자가 준 파일 이름은 쓰지 않고 UP-00001.dcm처럼 새 이름을 붙인다. (경로 탈출 방지)
- 같은 이름의 파일이 이미 있으면 덮어쓰지 않는다.
- 임시 폴더에 다 쓴 뒤 마지막에 옮겨, 일부만 저장된 채로 남지 않게 한다.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import tempfile
from pathlib import Path

import pydicom

from src.backend import cases, users
from src.backend.firebase_client import get_db

MAX_FILE_BYTES = 20 * 1024 * 1024  # 파일 하나 크기 상한 (20MB)
MAX_FILES = 500  # 한 번에 올릴 수 있는 파일 수 상한
DICOM_SUBDIR = "DICOM"  # 케이스 폴더 아래 영상 폴더 이름 (기존 데이터와 같음)
UPLOAD_PREFIX = "UP-"  # 올린 파일에 붙이는 이름 앞부분
_UPLOAD_NAME = re.compile(r"UP-(\d+)\.dcm")
_SHOWN_NAME_LENGTH = 60  # 오류 문구에 보여 줄 원래 파일 이름 길이


class StorageError(Exception):
    """영상 저장 실패. 메시지는 화면에 그대로 보여줄 수 있는 한국어 안내."""


# ==========================================
# 1. 경로
# ==========================================

def case_dicom_dir(train_dir, case_id: str) -> Path:
    """케이스 영상 폴더 <train_dir>/<케이스 ID>/DICOM. 케이스 ID 규칙과 위치를 검사한다."""

    try:
        case_id = cases._check_case_id(case_id)
    except cases.CaseError as error:
        raise StorageError(str(error)) from error

    root = Path(train_dir)
    target = root / case_id / DICOM_SUBDIR
    _ensure_inside(root, target)
    return target


def _ensure_inside(root: Path, path: Path) -> None:
    """심볼릭 링크 등을 따라가도 path가 root 안에 있는지 확인한다."""

    if not path.resolve().is_relative_to(root.resolve()):
        raise StorageError("저장 위치가 영상 폴더 밖을 가리킵니다. 관리자에게 문의하세요.")


# ==========================================
# 2. 파일 검사
# ==========================================

def _shown_name(name) -> str:
    """오류 문구에 쓸 원래 파일 이름 (폴더 부분을 떼고 길이를 줄인다)."""

    text = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    text = "".join(ch for ch in text if ch.isprintable()) or "이름 없음"
    if len(text) > _SHOWN_NAME_LENGTH:
        text = text[: _SHOWN_NAME_LENGTH - 3] + "..."
    return text


def _as_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def check_dicom_bytes(name: str, data: bytes) -> pydicom.Dataset:
    """올린 파일 하나가 저장할 수 있는 2D DICOM 영상인지 검사하고 데이터셋을 돌려준다.

    검사 항목
    - 크기: 0바이트가 아니고 MAX_FILE_BYTES 이하
    - DICOM 형식: 128바이트 머리말 뒤 'DICM' 표시가 있는 파일 (pydicom이 읽을 수 있어야 함)
    - 영상: 픽셀 데이터가 있고 2차원(흑백 한 장)으로 풀린다
    - cine 정렬에 쓰는 ImageOrientationPatient(6개 값), ImagePositionPatient(3개 값)가 있다
    """

    shown = _shown_name(name)

    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise StorageError(f"'{shown}' 파일 내용을 읽지 못했습니다.")
    size = len(data)
    if size == 0:
        raise StorageError(f"'{shown}' 파일이 비어 있습니다.")
    if size > MAX_FILE_BYTES:
        limit_mb = MAX_FILE_BYTES // (1024 * 1024)
        raise StorageError(f"'{shown}' 파일이 너무 큽니다. 파일 하나는 {limit_mb}MB까지 올릴 수 있습니다.")

    try:
        ds = pydicom.dcmread(io.BytesIO(bytes(data)))
    except Exception as error:  # InvalidDicomError, 잘린 파일 등 형식 오류 전부
        raise StorageError(f"'{shown}'은(는) DICOM 파일이 아닙니다.") from error

    if "PixelData" not in ds:
        raise StorageError(f"'{shown}'에는 영상(픽셀 데이터)이 없습니다.")

    try:
        pixels = ds.pixel_array
    except Exception as error:  # 압축 형식 미지원, 손상된 픽셀 데이터 등
        raise StorageError(f"'{shown}'의 영상을 읽지 못했습니다. 손상되었거나 지원하지 않는 형식입니다.") from error

    if pixels.ndim != 2:
        raise StorageError(f"'{shown}'은(는) 2차원 흑백 영상이 아닙니다. 한 장짜리 흑백 영상만 올릴 수 있습니다.")

    orientation = ds.get("ImageOrientationPatient")
    position = ds.get("ImagePositionPatient")
    if orientation is None or len(orientation) != 6 or position is None or len(position) != 3:
        raise StorageError(f"'{shown}'에 영상 방향·위치 정보(ImageOrientationPatient, ImagePositionPatient)가 없습니다.")

    return ds


def check_dicom_files(files) -> list[tuple[bytes, pydicom.Dataset]]:
    """올린 파일 목록 전체를 검사한다. 하나라도 문제가 있으면 StorageError.

    Returns: (파일 내용, 데이터셋) 목록. 시리즈 번호 → InstanceNumber → 올린 순서로 정렬한다.
        (기존 뷰어가 파일 이름 순으로 보여 주므로 저장 이름도 이 순서로 붙인다)
    """

    files = list(files or [])
    if not files:
        raise StorageError("저장할 DICOM 파일을 선택하세요.")
    if len(files) > MAX_FILES:
        raise StorageError(f"한 번에 {MAX_FILES}개까지 올릴 수 있습니다. (선택한 파일 {len(files)}개)")

    checked = []
    seen_uids: dict[str, str] = {}

    for index, item in enumerate(files):
        try:
            name, data = item
        except (TypeError, ValueError) as error:
            raise StorageError("올린 파일 정보가 올바르지 않습니다.") from error

        ds = check_dicom_bytes(name, data)

        uid = str(ds.get("SOPInstanceUID", "") or "")
        if uid:
            if uid in seen_uids:
                raise StorageError(
                    f"'{_shown_name(name)}'은(는) '{seen_uids[uid]}'와 같은 영상입니다. 한 번만 올리세요."
                )
            seen_uids[uid] = _shown_name(name)

        order = (_as_int(ds.get("SeriesNumber")), _as_int(ds.get("InstanceNumber")), index)
        checked.append((order, bytes(data), ds))

    checked.sort(key=lambda entry: entry[0])
    return [(data, ds) for _, data, ds in checked]


# ==========================================
# 3. 저장
# ==========================================

def _next_upload_number(folder: Path) -> int:
    """폴더에 있는 UP-xxxxx.dcm 중 가장 큰 번호 + 1."""

    if not folder.is_dir():
        return 1
    numbers = [
        int(match.group(1))
        for path in folder.iterdir()
        if (match := _UPLOAD_NAME.fullmatch(path.name))
    ]
    return max(numbers, default=0) + 1


def _upload_name(number: int) -> str:
    return f"{UPLOAD_PREFIX}{number:05d}.dcm"


def save_case_dicoms(
    actor_uid: str,
    case_id: str,
    files: list[tuple[str, bytes]],
    *,
    train_dir,
    db=None,
) -> list[Path]:
    """등록 담당자가 올린 DICOM 파일들을 <train_dir>/<케이스 ID>/DICOM/에 저장한다.

    files: (원래 파일 이름, 파일 내용) 목록. 원래 이름은 오류 안내에만 쓴다.
    Returns: 저장한 파일 경로 목록 (이름 순)
    Raises:
        users.PermissionDenied: 등록 담당자·관리자가 아닐 때
        StorageError: 케이스 ID, 파일 검사, 저장 실패 (아무것도 저장하지 않은 상태)

    Firestore에는 쓰지 않는다. 케이스 문서는 cases.register_case로 먼저 만든다.
    이미 영상이 있는 케이스에 올리면 기존 파일은 그대로 두고 새 번호로 추가한다.
    """

    db = db if db is not None else get_db()
    users.require_role(actor_uid, users.REGISTRAR, users.ADMIN, db=db)

    root = Path(train_dir)
    target_dir = case_dicom_dir(root, case_id)
    case_dir = target_dir.parent

    # 1) 하나라도 쓰기 전에 전부 검사한다.
    checked = check_dicom_files(files)

    if case_dir.exists() and not case_dir.is_dir():
        raise StorageError("같은 이름의 파일이 있어 케이스 폴더를 만들 수 없습니다. 관리자에게 문의하세요.")
    if target_dir.exists() and not target_dir.is_dir():
        raise StorageError("케이스 영상 폴더가 올바르지 않습니다. 관리자에게 문의하세요.")

    try:
        root.mkdir(parents=True, exist_ok=True)
        # 임시 폴더는 train_dir 바깥(같은 상위 폴더)에 만든다.
        # train_dir 안에 두면 저장 중에 뷰어 케이스 목록에 잠깐 보일 수 있다.
        # 같은 디스크여야 마지막 옮기기(rename/link)가 한 번에 끝난다.
        staging = Path(tempfile.mkdtemp(prefix=".upload-", dir=root.resolve().parent))
    except OSError as error:
        raise StorageError("영상을 저장할 폴더를 만들지 못했습니다. 관리자에게 문의하세요.") from error

    try:
        # 2) 임시 폴더에 새 이름으로 모두 쓴다.
        staged_dicom = staging / case_dir.name / DICOM_SUBDIR
        staged_dicom.mkdir(parents=True)
        first = _next_upload_number(target_dir)
        names = [_upload_name(first + offset) for offset in range(len(checked))]

        for name, (data, _) in zip(names, checked):
            (staged_dicom / name).write_bytes(data)

        # 3) 마지막에 제자리로 옮긴다.
        if not case_dir.exists():
            saved = _move_new_case(staging / case_dir.name, case_dir, names, root)
        else:
            saved = _move_into_existing(staged_dicom, target_dir, names, root)
    except OSError as error:
        raise StorageError("영상을 저장하지 못했습니다. 잠시 후 다시 시도하세요.") from error
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    return saved


def _move_new_case(staged_case: Path, case_dir: Path, names: list[str], root: Path) -> list[Path]:
    """새 케이스: 임시 케이스 폴더를 통째로 한 번에 옮긴다."""

    try:
        # 그 사이 누가 같은 케이스 폴더를 만들었다면 비어 있지 않은 폴더 위로는 rename이 실패한다.
        os.rename(staged_case, case_dir)
    except OSError as error:
        if case_dir.exists():
            raise StorageError("같은 케이스에 다른 업로드가 동시에 진행되었습니다. 다시 시도하세요.") from error
        raise

    target_dir = case_dir / DICOM_SUBDIR
    _ensure_inside(root, target_dir)
    return [target_dir / name for name in names]


def _move_into_existing(staged_dicom: Path, target_dir: Path, names: list[str], root: Path) -> list[Path]:
    """기존 케이스: 파일마다 link로 옮기고(같은 이름이면 실패해 덮어쓰지 않음), 중간에 실패하면 되돌린다."""

    target_dir.mkdir(exist_ok=True)
    _ensure_inside(root, target_dir)
    moved: list[Path] = []

    try:
        for name in names:
            destination = target_dir / name
            # os.link는 대상이 이미 있으면 FileExistsError로 실패한다. (덮어쓰기 방지)
            os.link(staged_dicom / name, destination)
            moved.append(destination)
    except OSError as error:
        for path in moved:
            path.unlink(missing_ok=True)
        if isinstance(error, FileExistsError):
            raise StorageError("같은 이름의 영상 파일이 이미 있습니다. 다시 시도하세요.") from error
        raise

    return moved


# ==========================================
# 4. 기존 케이스에 보완 영상 추가
# ==========================================

# 영상을 더할 수 있는 상태: 아직 배정 전(접수)이거나, 검토자가 보완을 요청했을 때
ADDABLE_STATUSES = (cases.RECEIVED, cases.REVISION)


def add_case_images(
    actor_uid: str,
    case: dict,
    files: list[tuple[str, bytes]],
    *,
    train_dir,
    db=None,
) -> list[Path]:
    """이미 등록된 케이스에 보완 영상을 추가한다. (등록 담당자 '보완 영상 추가')

    case: {"case_id", "status", ...} 케이스 문서. 상태가 없으면 '접수'로 본다.
    접수·보완 요청 상태에서만 추가할 수 있고, 케이스 영상 폴더가 이미 있어야 한다.
    나머지(파일 검사, 새 번호로 저장, 덮어쓰기 방지)는 save_case_dicoms와 같다.

    Raises:
        users.PermissionDenied: 등록 담당자·관리자가 아닐 때
        StorageError: 상태가 맞지 않거나, 케이스 폴더가 없거나, 저장에 실패했을 때

    상태는 넘겨받은 case로 검사한다. 화면에서 방금 읽은 케이스 문서를 넘긴다.
    """

    db = db if db is not None else get_db()
    # 상태·폴더를 알려 주기 전에 역할부터 확인한다. (save_case_dicoms에서 한 번 더 확인)
    users.require_role(actor_uid, users.REGISTRAR, users.ADMIN, db=db)

    case = case or {}
    status = case.get("status") or cases.RECEIVED
    if status not in ADDABLE_STATUSES:
        raise StorageError("검토가 진행 중이거나 끝난 케이스에는 영상을 추가할 수 없습니다.")

    case_id = case.get("case_id")
    case_dir = case_dicom_dir(train_dir, case_id).parent
    if not case_dir.is_dir():
        raise StorageError("이 케이스의 영상 폴더가 없습니다. 먼저 케이스 등록에서 영상을 올리세요.")

    return save_case_dicoms(actor_uid, case_id, files, train_dir=train_dir, db=db)

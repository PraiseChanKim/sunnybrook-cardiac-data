import numpy as np
import pydicom
import pytest
from pydicom.dataset import FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid

from src.imaging import dicom_info


def write_dicom(path, **tags):
    ds = pydicom.Dataset()
    ds.file_meta = FileMetaDataset()
    ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds.file_meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.4"
    ds.file_meta.MediaStorageSOPInstanceUID = generate_uid()
    ds.SOPInstanceUID = ds.file_meta.MediaStorageSOPInstanceUID
    ds.Rows = ds.Columns = 8
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.BitsAllocated = ds.BitsStored = 16
    ds.HighBit = 15
    ds.PixelRepresentation = 0
    ds.PixelData = np.zeros((8, 8), np.uint16).tobytes()
    for key, value in tags.items():
        setattr(ds, key, value)
    ds.save_as(path, enforce_file_format=True)
    return path


FULL_TAGS = dict(
    Modality="MR",
    Manufacturer="GE MEDICAL SYSTEMS",
    MagneticFieldStrength=1.5,
    SeriesDescription="CINE SAX",
    PixelSpacing=[1.367188, 1.367188],
    SliceThickness=8,
    SliceLocation=-12.5,
    TriggerTime=18.75,
    RepetitionTime=3.4,
    EchoTime=1.5,
    FlipAngle=45,
    InstanceNumber=7,
)

PRIVATE_TAGS = dict(
    PatientName="Hong^Gildong",
    PatientID="PID-12345",
    PatientBirthDate="19800101",
    InstitutionName="Secret Hospital",
    StudyDate="20090101",
    AccessionNumber="ACC999",
)


def test_details_show_whitelisted_tags(tmp_path):
    path = write_dicom(tmp_path / "a.dcm", **FULL_TAGS)
    rows = dict(dicom_info.dicom_details(path))

    assert rows["검사 종류 (Modality)"] == "MR"
    assert rows["장비 제조사"] == "GE MEDICAL SYSTEMS"
    assert rows["자기장 세기"] == "1.5 T"
    assert rows["시리즈 설명"] == "CINE SAX"
    assert rows["영상 크기 (행 × 열)"] == "8 × 8"
    assert rows["픽셀 간격"] == "1.36719 × 1.36719 mm"
    assert rows["단면 두께"] == "8 mm"
    assert rows["단면 위치 (SliceLocation)"] == "-12.5 mm"
    assert rows["심장 주기 시점 (TriggerTime)"] == "18.75 ms"
    assert rows["반복 시간 / 에코 시간 (TR / TE)"] == "3.4 / 1.5 ms"
    assert rows["숙임각 (Flip Angle)"] == "45°"
    assert rows["영상 번호 (InstanceNumber)"] == "7"
    assert all(isinstance(v, str) for v in rows.values())


def test_details_skip_missing_tags(tmp_path):
    path = write_dicom(tmp_path / "a.dcm", Modality="MR", RepetitionTime=3.0)
    rows = dicom_info.dicom_details(path)

    # TE가 없으면 TR/TE 줄도 보여주지 않는다.
    assert rows == [("검사 종류 (Modality)", "MR"), ("영상 크기 (행 × 열)", "8 × 8")]


def test_details_never_leak_patient_information(tmp_path):
    path = write_dicom(tmp_path / "a.dcm", **FULL_TAGS, **PRIVATE_TAGS)
    rows = dicom_info.dicom_details(path)
    text = " ".join(f"{label} {value}" for label, value in rows)

    for secret in ("Hong", "Gildong", "PID-12345", "19800101", "Secret Hospital",
                   "20090101", "ACC999"):
        assert secret not in text
    for word in ("Patient", "환자", "생년", "기관", "날짜"):
        assert word not in text


def test_details_reject_non_dicom(tmp_path):
    path = tmp_path / "not.dcm"
    path.write_bytes(b"hello")

    with pytest.raises(ValueError, match="DICOM"):
        dicom_info.dicom_details(path)


def test_pixel_spacing(tmp_path):
    with_spacing = write_dicom(tmp_path / "a.dcm", PixelSpacing=[1.25, 1.5])
    without = write_dicom(tmp_path / "b.dcm")

    assert dicom_info.pixel_spacing_mm(with_spacing) == (1.25, 1.5)
    assert dicom_info.pixel_spacing_mm(without) is None


def test_area_px_to_mm2():
    assert dicom_info.area_px_to_mm2(100, (1.25, 1.5)) == 187.5
    assert dicom_info.area_px_to_mm2(3, (1.367188, 1.367188)) == pytest.approx(5.6)
    assert dicom_info.area_px_to_mm2(100, None) is None
    assert dicom_info.area_px_to_mm2(None, (1.0, 1.0)) is None

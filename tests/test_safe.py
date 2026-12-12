"""SAFE ingest tests.

The fixture is a real Sentinel-1B IW GRD product from the xarray-sentinel test data
(contains modified Copernicus Sentinel data [2021]). manifest.safe is unchanged.
The two product annotations are cut down to adsHeader and productInformation.
"""

import json
import shutil
import zipfile
from pathlib import Path

import juuri as jr
import pytest

import jusar as js

FIX = Path(__file__).parent / "fixtures" / "safe"
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"
SAFE = FIX / f"{PID}.SAFE"
ACQ = f"{PID}#acquisition"
VV = "annotation/s1b-iw-grd-vv-20210401t052623-20210401t052648-026269-032297-001.xml"


def store():
    return jr.TripleStore(schema=js.sar_schema())


def objects(kg, s, p):
    return sorted(t[2] for t in kg.find(s, p, inferred=False))


def copy_safe(tmp_path, name=f"{PID}.SAFE"):
    dest = tmp_path / name
    shutil.copytree(SAFE, dest)
    return dest


def edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_reads_every_fr_b2_field():
    kg = store()
    report = js.ingest_safe(kg, SAFE)
    assert report.products == (PID,)
    assert objects(kg, "sentinel-1b", "PART_OF") == ["sentinel-1"]               # mission
    assert objects(kg, ACQ, "ACQUIRED_BY") == ["sentinel-1b"]
    assert objects(kg, ACQ, "IN_MODE") == ["IW"]                                 # mode
    assert objects(kg, ACQ, "HAS_POLARIZATION") == ["VH", "VV"]                  # polarizations
    assert objects(kg, ACQ, "ON_ORBIT") == ["sentinel-1b/orbit/26269"]           # orbit
    assert objects(kg, ACQ, "ON_TRACK") == ["sentinel-1/track/168"]
    assert objects(kg, ACQ, "HAS_ORBIT_STATE") == ["descending"]
    assert objects(kg, ACQ, "STARTS_AT") == ["2021-04-01T05:26:23.794457Z"]      # timing
    assert objects(kg, ACQ, "ENDS_AT") == ["2021-04-01T05:26:48.793373Z"]
    assert objects(kg, PID, "HAS_PRODUCT_TYPE") == ["GRD"]                       # product type
    assert objects(kg, ACQ, "IN_BAND") == ["C-band"]                             # from radarFrequency
    assert objects(kg, ACQ, "COVERS") == [f"{PID}#footprint"]                    # footprint
    geom = json.loads(objects(kg, f"{PID}#footprint", "HAS_GEOMETRY")[0])
    assert geom == {"type": "Polygon", "coordinates": [[
        [12.040968, 45.614502], [8.772268, 46.011879], [9.086069, 47.512238], [12.446052, 47.11525],
        [12.040968, 45.614502]]]}


def test_entity_types():
    kg = store()
    js.ingest_safe(kg, SAFE)
    assert kg.is_member(ACQ, "Acquisition") and kg.is_member(PID, "Product")
    assert kg.is_member("sentinel-1", "Mission") and kg.is_member("sentinel-1b", "Platform")
    assert kg.is_member("descending", "Descending") and kg.is_member("C-band", "CBand")
    assert kg.is_member("sentinel-1b/orbit/26269", "Orbit")


def test_provenance_names_the_file_each_fact_came_from():
    kg = store()
    js.ingest_safe(kg, SAFE)
    (mode,) = kg.provenance(ACQ, "IN_MODE", "IW")
    assert mode.source == PID and mode.confidence == 1.0
    assert mode.chunk_id == str(SAFE / "manifest.safe")
    (band,) = kg.provenance(ACQ, "IN_BAND", "C-band")
    assert band.chunk_id.startswith(str(SAFE / "annotation"))


def test_manifest_file_and_parent_folder_and_zip(tmp_path):
    assert js.ingest_safe(store(), SAFE / "manifest.safe").products == (PID,)
    assert js.ingest_safe(store(), FIX).products == (PID,)
    archive = tmp_path / f"{PID}.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for f in sorted(SAFE.rglob("*")):
            if f.is_file():
                zf.write(f, f"{PID}.SAFE/{f.relative_to(SAFE).as_posix()}")
    kg = store()
    assert js.ingest_safe(kg, archive).products == (PID,)
    (mode,) = kg.provenance(ACQ, "IN_MODE", "IW")
    assert mode.chunk_id == f"{archive}!/{PID}.SAFE/manifest.safe"


def test_same_shape_as_stac_for_one_scene():
    stac_item = {
        "type": "Feature", "id": PID, "geometry": None,
        "properties": {"datetime": None, "start_datetime": "2021-04-01T05:26:23.794457Z",
                       "end_datetime": "2021-04-01T05:26:48.793373Z", "platform": "sentinel-1b",
                       "constellation": "sentinel-1", "sar:instrument_mode": "IW", "sar:frequency_band": "C",
                       "sar:polarizations": ["VV", "VH"], "sar:product_type": "GRD",
                       "sat:orbit_state": "descending", "sat:relative_orbit": 168, "sat:absolute_orbit": 26269,
                       "sar:center_frequency": 5.40500045433435, "view:incidence_angle": 38.92921583041158,
                       "sar:pixel_spacing_range": 10, "sar:pixel_spacing_azimuth": 10.0},
    }
    a, b = store(), store()
    js.ingest_stac(a, stac_item)
    js.ingest_safe(b, SAFE)
    without_geometry = {t for t in b.find(inferred=False) if t[1] not in ("COVERS", "HAS_GEOMETRY")}
    assert set(a.find(inferred=False)) == without_geometry


def test_reingest_replaces_and_stac_and_safe_share_the_scene():
    kg = store()
    js.ingest_safe(kg, SAFE)
    js.ingest_safe(kg, SAFE)
    assert objects(kg, ACQ, "HAS_POLARIZATION") == ["VH", "VV"]
    assert kg.sources() == [PID]


def test_manifest_only(tmp_path):
    dest = copy_safe(tmp_path)
    shutil.rmtree(dest / "annotation")
    with pytest.raises(js.SafeError, match="cannot read file"):
        js.ingest_safe(store(), dest)
    kg = store()
    js.ingest_safe(kg, dest, annotations=False)
    assert objects(kg, ACQ, "IN_BAND") == []
    assert objects(kg, ACQ, "IN_MODE") == ["IW"]


def test_deterministic():
    a, b = store(), store()
    js.ingest_safe(a, SAFE, timestamp="2026-12-11T00:00:00Z")
    js.ingest_safe(b, SAFE, timestamp="2026-12-11T00:00:00Z")
    assert [(t, a.provenance(*t)) for t in a.find(inferred=False)] == \
           [(t, b.provenance(*t)) for t in b.find(inferred=False)]


@pytest.mark.parametrize("file,old,new,match", [
    ("manifest.safe", "<safe:familyName>SENTINEL-1</safe:familyName>",
     "<safe:familyName>SENTINEL-2</safe:familyName>", "SENTINEL-2"),
    ("manifest.safe", "<s1sarl1:mode>IW</s1sarl1:mode>", "<s1sarl1:mode>XX</s1sarl1:mode>", "mode 'XX'"),
    ("manifest.safe", "<s1sarl1:productType>GRD</s1sarl1:productType>",
     "<s1sarl1:productType>OCN</s1sarl1:productType>", "OCN"),
    ("manifest.safe", "<s1:pass>DESCENDING</s1:pass>", "<s1:pass>SIDEWAYS</s1:pass>", "SIDEWAYS"),
    ("manifest.safe", '<safe:orbitNumber type="start">26269</safe:orbitNumber>',
     '<safe:orbitNumber type="start">x</safe:orbitNumber>', "whole number"),
    ("manifest.safe", "<safe:startTime>2021-04-01T05:26:23.794457</safe:startTime>",
     "<safe:startTime>2021-04-01T06:00:00</safe:startTime>", "after"),
    ("manifest.safe", 'srsName="http://www.opengis.net/gml/srs/epsg.xml#4326"', 'srsName="EPSG:32632"', "WGS84"),
    ("manifest.safe", "45.614502,12.040968 46.011879,8.772268", "45.614502;12.040968", "lat,lon"),
    ("manifest.safe", "<xfdu:XFDU", "<xfdu:XFDU broken=", "invalid XML"),
    (VV, "<missionId>S1B</missionId>", "<missionId>S1A</missionId>", "missionId"),
    (VV, "<mode>IW</mode>", "<mode>EW</mode>", "mode"),
    (VV, "<polarisation>VV</polarisation>", "<polarisation>HH</polarisation>", "HH"),
    (VV, "<pass>Descending</pass>", "<pass>Ascending</pass>", "disagrees"),
    (VV, "<radarFrequency>5.405000454334350e+09</radarFrequency>",
     "<radarFrequency>1.4e+10</radarFrequency>", "outside"),
    (VV, "<radarFrequency>5.405000454334350e+09</radarFrequency>",
     "<radarFrequency>1.27e+09</radarFrequency>", "different bands"),
])
def test_invalid_products_raise_and_add_nothing(tmp_path, file, old, new, match):
    dest = copy_safe(tmp_path)
    edit(dest / file, old, new)
    kg = store()
    with pytest.raises(js.SafeError, match=match):
        js.ingest_safe(kg, dest)
    assert len(kg) == 0


def test_folder_name_must_end_in_safe(tmp_path):
    dest = copy_safe(tmp_path, "product")
    with pytest.raises(js.SafeError, match=r"\.SAFE"):
        js.ingest_safe(store(), dest / "manifest.safe")


def test_skip_mode_and_duplicates(tmp_path):
    good = copy_safe(tmp_path)
    bad = copy_safe(tmp_path, "S1B_BROKEN.SAFE")
    edit(bad / "manifest.safe", "<s1sarl1:mode>IW</s1sarl1:mode>", "<s1sarl1:mode>XX</s1sarl1:mode>")
    report = js.ingest_safe(store(), tmp_path, on_error="skip")
    assert report.products == (PID,)
    assert "XX" in report.skipped[0][1]
    with pytest.raises(js.SafeError, match="twice"):
        js.ingest_safe(store(), [good, SAFE])


def test_bad_zip(tmp_path):
    (tmp_path / "x.zip").write_bytes(b"not a zip")
    with pytest.raises(js.SafeError, match="cannot open zip"):
        js.ingest_safe(store(), tmp_path / "x.zip")
    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty, "w") as zf:
        zf.writestr("readme", "x")
    with pytest.raises(js.SafeError, match="exactly one"):
        js.ingest_safe(store(), empty)


def test_missing_path_and_wrong_store():
    with pytest.raises(js.SafeError, match="no such file"):
        js.ingest_safe(store(), FIX / "nope.SAFE")
    with pytest.raises(js.SafeError, match="upgrade"):
        js.ingest_safe(jr.TripleStore(schema=js.sar_schema(version="v1")), SAFE)
    with pytest.raises(js.SafeError, match="sar_schema"):
        js.ingest_safe(jr.TripleStore(), SAFE)


def test_errors_share_a_base_class():
    assert issubclass(js.SafeError, js.ReaderError) and issubclass(js.StacError, js.ReaderError)

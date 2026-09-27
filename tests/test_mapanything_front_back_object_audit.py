import inspect
import json
from pathlib import Path

import pytest
from PIL import Image

from scripts import mapanything_front_back_object_audit as audit


def _write_fixture(tmp_path: Path, monkeypatch):
    front_dir = tmp_path / "front-images"
    back_dir = tmp_path / "back-images"
    front_dir.mkdir()
    back_dir.mkdir()
    front_path = front_dir / "front.jpg"
    back_path = back_dir / "back.jpg"
    Image.new("RGB", audit.SOURCE_IMAGE_SIZE, (30, 150, 70)).save(front_path)
    Image.new("RGB", audit.SOURCE_IMAGE_SIZE, (80, 90, 170)).save(back_path)
    front_hash = audit.sha256_file(front_path)
    back_hash = audit.sha256_file(back_path)
    rows = []
    for index in range(96):
        stable = index < 92
        point_index = index if index < 77 else index - 77 if index < 92 else index
        rows.append(
            {
                "match_id": f"pair-{index:03d}",
                "pair_group": f"front-view-{index:03d}|back-view-{index:03d}",
                "pair_group_fold": index % 4,
                "estimator_selected": stable and index < 77,
                "bilateral_mapping": True,
                "primary_stable_bilateral": stable,
                "front_xyz": [float(point_index), 1.0, 2.0],
                "back_xyz": [float(point_index), 3.0, 4.0],
                "residual": 0.01,
                "ransac_inlier": index % 2 == 0,
                "front": {
                    "image_filename": front_path.name,
                    "feature_xy_px": [10.5, 22.25],
                    "processed_image_sha256": front_hash,
                    "image_size_width_height": list(audit.SOURCE_IMAGE_SIZE),
                },
                "back": {
                    "image_filename": back_path.name,
                    "feature_xy_px": [201.75, 400.5],
                    "processed_image_sha256": back_hash,
                    "image_size_width_height": list(audit.SOURCE_IMAGE_SIZE),
                },
            }
        )
    prefit_path = tmp_path / "prefit-audit.json"
    prefit_path.write_text('{"image_only":true}\n', encoding="utf-8")
    monkeypatch.setattr(
        audit, "EXPECTED_PREFIT_AUDIT_SHA256", audit.sha256_file(prefit_path)
    )
    manifest = {
        "correspondences": rows,
        "mapping": {"bilateral_total": 96},
        "pre_fit_image_only_background_audit": {
            "sha256": audit.EXPECTED_PREFIT_AUDIT_SHA256
        },
    }
    manifest_path = tmp_path / "correspondences.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    packet_root = tmp_path / "generated" / "blind-packet"
    key_path = tmp_path / "generated" / "coordinator-only" / "key.json"
    result = audit.prepare_blind_packet(
        manifest_path=manifest_path,
        packet_root=packet_root,
        key_path=key_path,
        front_image_dir=front_dir,
        back_image_dir=back_dir,
        prefit_audit_path=prefit_path,
        expected_sha256=audit.sha256_file(manifest_path),
    )
    return {
        "manifest": manifest,
        "manifest_path": manifest_path,
        "packet_root": packet_root,
        "key_path": key_path,
        "result": result,
        "prefit_path": prefit_path,
    }


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    return _write_fixture(tmp_path, monkeypatch)


def test_prepare_includes_all_92_once_and_keeps_fit_fields_out_of_packet(prepared):
    packet_path = prepared["result"]["packet_manifest"]
    packet = json.loads(packet_path.read_text(encoding="utf-8"))
    key = json.loads(prepared["key_path"].read_text(encoding="utf-8"))
    ids = [entry["blind_id"] for entry in packet["entries"]]

    assert packet["seed"] == 114
    assert len(ids) == 92
    assert len(ids) == len(set(ids))
    assert set(ids) == {f"B{index:03d}" for index in range(1, 93)}
    assert len(key["entries"]) == 92
    assert len({entry["match_id"] for entry in key["entries"]}) == 92
    serialized_packet = json.dumps(packet)
    for forbidden in (
        "pair_group",
        "pair_group_fold",
        "residual",
        "ransac_inlier",
        "consensus",
        "threshold_support",
        "estimator_selected",
        "front.jpg",
        "back.jpg",
    ):
        assert forbidden not in serialized_packet
    assert all("fold" not in entry and "group" not in entry for entry in key["entries"])
    assert packet["entries"][0]["panel_file"].endswith(".png")


def test_prepare_is_seed_deterministic_and_preserves_exact_feature_pixels(
    prepared, tmp_path
):
    second = tmp_path / "second"
    result = audit.prepare_blind_packet(
        manifest_path=prepared["manifest_path"],
        packet_root=second / "blind-packet",
        key_path=second / "coordinator-only" / "key.json",
        front_image_dir=tmp_path / "front-images",
        back_image_dir=tmp_path / "back-images",
        prefit_audit_path=prepared["prefit_path"],
        expected_sha256=audit.sha256_file(prepared["manifest_path"]),
    )
    first_manifest = prepared["result"]["packet_manifest"].read_bytes()
    second_manifest = result["packet_manifest"].read_bytes()
    assert first_manifest == second_manifest
    first_key = json.loads(prepared["key_path"].read_text(encoding="utf-8"))
    second_key = json.loads(result["blind_id_key"].read_text(encoding="utf-8"))
    assert first_key == second_key
    assert first_key["entries"][0]["front_feature_xy_px"] == [10.5, 22.25]
    assert first_key["entries"][0]["back_feature_xy_px"] == [201.75, 400.5]
    with Image.open(
        prepared["packet_root"]
        / "panels"
        / f"{first_key['entries'][0]['blind_id']}.png"
    ) as panel:
        assert panel.info == {}
        assert panel.width > audit.SOURCE_IMAGE_SIZE[0] * 2


def test_manifest_hash_gate_fails_before_creating_packet(prepared, tmp_path):
    target = tmp_path / "must-not-exist"
    with pytest.raises(ValueError, match="SHA-256 gate"):
        audit.prepare_blind_packet(
            manifest_path=prepared["manifest_path"],
            packet_root=target / "blind-packet",
            key_path=target / "key.json",
            front_image_dir=tmp_path / "front-images",
            back_image_dir=tmp_path / "back-images",
            prefit_audit_path=prepared["prefit_path"],
            expected_sha256="0" * 64,
        )
    assert not target.exists()


def test_blind_binding_must_match_deterministic_packet_and_key(
    prepared, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        audit, "EXPECTED_SOURCE_SHA256", audit.sha256_file(prepared["manifest_path"])
    )
    result = audit.verify_reproducible_blind_binding(
        packet_manifest_path=prepared["packet_root"] / "packet-manifest.json",
        key_path=prepared["key_path"],
        manifest_path=prepared["manifest_path"],
        prefit_audit_path=prepared["prefit_path"],
        front_image_dir=tmp_path / "front-images",
        back_image_dir=tmp_path / "back-images",
    )
    assert result["deterministic_rebuild_verified"] is True
    packet = json.loads((prepared["packet_root"] / "packet-manifest.json").read_text())
    sheet_path = prepared["packet_root"] / packet["review_sheets"][0]["sheet_file"]
    original_sheet = sheet_path.read_bytes()
    sheet_path.write_bytes(original_sheet + b"tampered")
    with pytest.raises(ValueError, match="review-sheet SHA-256"):
        audit.verify_reproducible_blind_binding(
            packet_manifest_path=prepared["packet_root"] / "packet-manifest.json",
            key_path=prepared["key_path"],
            manifest_path=prepared["manifest_path"],
            prefit_audit_path=prepared["prefit_path"],
            front_image_dir=tmp_path / "front-images",
            back_image_dir=tmp_path / "back-images",
        )
    sheet_path.write_bytes(original_sheet)
    original_key = prepared["key_path"].read_bytes()
    changed_key = json.loads(original_key)
    changed_key["entries"][0]["image_a_is_front"] = not changed_key["entries"][0][
        "image_a_is_front"
    ]
    prepared["key_path"].write_text(json.dumps(changed_key), encoding="utf-8")
    with pytest.raises(ValueError, match="blind-ID key differs"):
        audit.verify_reproducible_blind_binding(
            packet_manifest_path=prepared["packet_root"] / "packet-manifest.json",
            key_path=prepared["key_path"],
            manifest_path=prepared["manifest_path"],
            prefit_audit_path=prepared["prefit_path"],
            front_image_dir=tmp_path / "front-images",
            back_image_dir=tmp_path / "back-images",
        )
    prepared["key_path"].write_bytes(original_key)


def test_pair_category_and_conservative_disagreement_resolution():
    assert audit.pair_category("ROBOT_RIGID", "ROBOT_RIGID") == "ROBOT_ROBOT"
    assert (
        audit.pair_category("BACKGROUND_STATIC", "BACKGROUND_STATIC")
        == "BACKGROUND_BACKGROUND"
    )
    assert audit.pair_category("ROBOT_RIGID", "BACKGROUND_STATIC") == "MIXED"
    assert audit.pair_category("BOUNDARY_OR_OCCLUSION", "ROBOT_RIGID") == "AMBIGUOUS"
    assert (
        audit._resolve_side_label(["ROBOT_RIGID", "BACKGROUND_STATIC"]) == "UNCERTAIN"
    )
    assert (
        audit._resolve_side_label(["ROBOT_RIGID", "ROBOT_RIGID", "UNCERTAIN"])
        == "UNCERTAIN"
    )
    assert (
        audit._resolve_side_label(
            ["BACKGROUND_STATIC", "BACKGROUND_STATIC", "UNCERTAIN"]
        )
        == "BACKGROUND_STATIC"
    )


def test_compact_reviewer_labels_expand_to_exact_blind_ids_and_context():
    reviewer = {
        "compact_label_codes": ["SR"] + ["GG"] * 91,
        "background_context_overrides": {"B002:A": "other_static_background"},
    }
    cases = audit._expand_compact_reviewer_labels(reviewer, "reviewer-01")
    assert len(cases) == 92
    assert cases[0] == {
        "blind_id": "B001",
        "A_label": "BACKGROUND_STATIC",
        "A_background_context": "green_work_mat_grid",
        "B_label": "ROBOT_RIGID",
        "B_background_context": "not_applicable",
    }
    assert cases[1]["A_background_context"] == "other_static_background"
    with pytest.raises(ValueError, match="exactly 92"):
        audit._expand_compact_reviewer_labels(
            {"compact_label_codes": ["GG"]}, "reviewer-01"
        )


def test_freeze_preserves_reviewer_labels_and_does_not_unblind(
    prepared, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        audit, "EXPECTED_SOURCE_SHA256", audit.sha256_file(prepared["manifest_path"])
    )
    packet = json.loads((prepared["packet_root"] / "packet-manifest.json").read_text())
    reviewer_paths = []
    for reviewer in range(2):
        cases = []
        for index, item in enumerate(packet["entries"]):
            a_label = "BACKGROUND_STATIC"
            b_label = "ROBOT_RIGID"
            if reviewer == 1 and index == 0:
                a_label = "ROBOT_RIGID"
            cases.append(
                {
                    "blind_id": item["blind_id"],
                    "A_label": a_label,
                    "B_label": b_label,
                    "A_background_context": "green_work_mat_grid"
                    if a_label == "BACKGROUND_STATIC"
                    else "not_applicable",
                    "B_background_context": "not_applicable",
                    "A_visual_note": "green grid visible"
                    if a_label == "BACKGROUND_STATIC"
                    else "",
                    "B_visual_note": "",
                }
            )
        path = tmp_path / f"reviewer-{reviewer + 1}.json"
        path.write_text(
            json.dumps(
                {
                    "reviewer_id": f"reviewer-{reviewer + 1:02d}",
                    "image_review_reliable": True,
                    "cases": cases,
                }
            ),
            encoding="utf-8",
        )
        reviewer_paths.append(path)
    freeze_path = tmp_path / "freeze.json"
    result = audit.freeze_annotations(
        packet_manifest_path=prepared["packet_root"] / "packet-manifest.json",
        reviewer_annotation_paths=reviewer_paths,
        freeze_path=freeze_path,
    )
    frozen = audit.verify_frozen_annotations(freeze_path, result["freeze_sha256"])
    assert frozen["agreement"]["exact_side_agreement"]["A"]["denominator"] == 92
    assert frozen["agreement"]["exact_side_agreement"]["B"]["denominator"] == 92

    first = frozen["resolved_cases"][0]
    assert first["reviewer_labels"]["reviewer-01"]["A_label"] == "BACKGROUND_STATIC"
    assert first["reviewer_labels"]["reviewer-02"]["A_label"] == "ROBOT_RIGID"
    assert first["resolved_A_label"] == "UNCERTAIN"
    assert first["resolved_pair_category"] == "AMBIGUOUS"
    serialized = json.dumps(frozen)
    for hidden in (
        "pair_group",
        "pair_group_fold",
        "residual",
        "consensus",
        "threshold_support",
        "representative_match_id",
    ):
        assert hidden not in serialized
    with pytest.raises(ValueError, match="freeze SHA-256"):
        audit.verify_frozen_annotations(freeze_path, "0" * 64)


def test_duplicate_mapping_retains_92_rows_but_selects_77_representatives():
    rows = []
    for index in range(77):
        rows.append(
            {
                "match_id": f"base-{index:02d}",
                "pair_group": f"z-group-{index:02d}",
                "front_xyz": [float(index), 1.0, 2.0],
                "back_xyz": [float(index), 3.0, 4.0],
            }
        )
    for index in range(15):
        rows.append(
            {
                "match_id": f"duplicate-{index:02d}",
                "pair_group": f"a-duplicate-{index:02d}",
                "front_xyz": [float(index), 1.0, 2.0],
                "back_xyz": [float(index), 3.0, 4.0],
            }
        )
    mapping, representatives = audit.duplicate_representative_map(rows)

    assert len(mapping) == 92
    assert len(representatives) == 77
    assert (
        sum(match_id != representative for match_id, representative in mapping.items())
        == 15
    )
    assert mapping["base-00"] == "duplicate-00"


def test_spatial_cells_match_the_pinned_issue_112_method():
    np = pytest.importorskip("numpy")
    from scripts import mapanything_front_back_depthaware_sim3 as prior

    points = [[float(i), float(i % 4), float(i % 7)] for i in range(20)]
    ours = audit._spatial_support(points)
    pinned = prior._spatial_support(np.asarray(points, dtype=float))
    assert ours == pinned


def test_saved_mask_and_final_threshold_counts_remain_distinct():
    fold3 = audit.saved_and_threshold_count_record(27, 26)
    assert fold3 == {
        "saved_ransac_mask_count": 27,
        "final_transform_threshold_support_count": 26,
        "threshold_minus_saved_mask_count": -1,
    }


def test_audit_execution_has_no_registration_or_fit_metadata_reader():
    source = inspect.getsource(audit)
    assert "ransac_sim3(" not in source
    assert "run_frozen_registration(" not in source
    prepare_source = inspect.getsource(audit.prepare_blind_packet)
    assert "POSTFIT_ANALYSIS" not in prepare_source
    assert "POSTFIT_SUPPORT_AUDIT" not in prepare_source


def test_analyze_requires_freeze_before_reading_hidden_reports(prepared, tmp_path):
    invalid_freeze = tmp_path / "invalid-freeze.json"
    invalid_freeze.write_text(json.dumps({"freeze_sha256": "0" * 64}), encoding="utf-8")
    with pytest.raises(ValueError, match="freeze SHA-256"):
        audit.analyze_frozen_annotations(
            freeze_path=invalid_freeze,
            expected_freeze_sha256="0" * 64,
            analysis_path=tmp_path / "must-not-read-analysis.json",
            support_audit_path=tmp_path / "must-not-read-support.json",
            output_path=tmp_path / "must-not-write-result.json",
        )


def test_postfreeze_join_preserves_duplicate_and_fold3_support_counts(
    prepared, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        audit, "EXPECTED_SOURCE_SHA256", audit.sha256_file(prepared["manifest_path"])
    )
    monkeypatch.setattr(audit, "MAIN_IMAGE_DIR", tmp_path / "front-images")
    monkeypatch.setattr(audit, "BACK_IMAGE_DIR", tmp_path / "back-images")
    packet_path = prepared["packet_root"] / "packet-manifest.json"
    packet = json.loads(packet_path.read_text(encoding="utf-8"))
    reviewer_paths = []
    for reviewer in range(3):
        cases = []
        for index, entry in enumerate(packet["entries"]):
            label = (
                "ROBOT_RIGID"
                if index < 30
                else "BACKGROUND_STATIC"
                if index < 60
                else "UNCERTAIN"
            )
            context = (
                "green_work_mat_grid"
                if label == "BACKGROUND_STATIC"
                else "not_applicable"
            )
            cases.append(
                {
                    "blind_id": entry["blind_id"],
                    "A_label": label,
                    "B_label": label,
                    "A_background_context": context,
                    "B_background_context": context,
                    "A_visual_note": "green mat grid"
                    if context == "green_work_mat_grid"
                    else "",
                    "B_visual_note": "green mat grid"
                    if context == "green_work_mat_grid"
                    else "",
                }
            )
        path = tmp_path / f"reviewer-{reviewer + 1}.json"
        path.write_text(
            json.dumps(
                {
                    "reviewer_id": f"reviewer-{reviewer + 1:02d}",
                    "image_review_reliable": True,
                    "cases": cases,
                }
            ),
            encoding="utf-8",
        )
        reviewer_paths.append(path)
    freeze_path = tmp_path / "freeze.json"
    freeze_result = audit.freeze_annotations(
        packet_manifest_path=packet_path,
        reviewer_annotation_paths=reviewer_paths,
        freeze_path=freeze_path,
    )

    manifest = prepared["manifest"]
    match_ids = [
        row["match_id"]
        for row in manifest["correspondences"]
        if row["estimator_selected"]
    ]
    blind_id_by_match = {
        entry["match_id"]: entry["blind_id"]
        for entry in json.loads(prepared["key_path"].read_text())["entries"]
    }
    background_match_ids = [
        match_id
        for match_id in match_ids
        if 31 <= int(blind_id_by_match[match_id][1:]) <= 60
    ]
    threshold_membership = {match_id: [] for match_id in match_ids}
    folds = {}
    support_folds = {}
    for fold in range(4):
        threshold_ids = (
            background_match_ids[:26] if fold == 3 else background_match_ids[:5]
        )
        for match_id in threshold_ids:
            threshold_membership[match_id].append(fold)
        saved_count = 27 if fold == 3 else 8
        folds[str(fold)] = {
            "fit_consensus_count": saved_count,
            "fit_consensus_group_count": 4,
            "fit_consensus_groups": [f"group-{index}" for index in range(4)],
        }
        support_folds[str(fold)] = {
            "ransac_returned_mask_count_recorded_by_original_run": saved_count,
            "stored_final_transform_threshold_rescore_count": len(threshold_ids),
        }
    analysis_path = tmp_path / "analysis.json"
    analysis_path.write_text(
        json.dumps(
            {
                "frozen_manifest_sha256": audit.EXPECTED_SOURCE_SHA256,
                "sim3_estimation": {"folds": folds},
            }
        ),
        encoding="utf-8",
    )
    support_path = tmp_path / "support.json"
    support_path.write_text(
        json.dumps(
            {
                "frozen_manifest_sha256": audit.EXPECTED_SOURCE_SHA256,
                "protected_sources_unchanged": True,
                "stored_final_transform_threshold_support_fold_membership": threshold_membership,
                "folds": support_folds,
            }
        ),
        encoding="utf-8",
    )
    output_path = tmp_path / "final-audit.json"
    result = audit.analyze_frozen_annotations(
        freeze_path=freeze_path,
        expected_freeze_sha256=freeze_result["freeze_sha256"],
        manifest_path=prepared["manifest_path"],
        key_path=prepared["key_path"],
        packet_manifest_path=packet_path,
        prefit_audit_path=prepared["prefit_path"],
        front_image_dir=tmp_path / "front-images",
        back_image_dir=tmp_path / "back-images",
        analysis_path=analysis_path,
        support_audit_path=support_path,
        output_path=output_path,
    )
    final = json.loads(output_path.read_text(encoding="utf-8"))

    assert result["outcome"] == "B"
    assert len(final["source_side_observations"]) == 92
    assert (
        len(
            final["populations"]["77_estimator_representatives"]["pair_category_counts"]
        )
        == 4
    )
    assert final["populations"]["15_duplicate_derived_observations"]["count"] == 15
    assert len(final["duplicate_provenance"]) == 92
    assert final["fold_support"]["3"]["saved_ransac_mask"]["count"] == 27
    assert (
        final["fold_support"]["3"]["final_transform_threshold_support"]["count"] == 26
    )
    assert final["fold_support"]["3"]["threshold_minus_saved_mask_count"] == -1
    assert (
        final["fold_support"]["3"]["saved_ransac_mask"]["pair_category_counts"] is None
    )
    assert final["saved_mask_membership_complete"] is False
    assert final["blind_binding_verification"]["deterministic_rebuild_verified"] is True
    assert (
        final["reviewer_agreement_recomputed_from_frozen_labels"][
            "exact_side_agreement"
        ]["A"]["denominator"]
        == 92
    )

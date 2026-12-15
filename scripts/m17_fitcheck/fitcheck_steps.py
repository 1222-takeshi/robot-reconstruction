"""Step definitions for the M17 fit-check session tool (Issue #220).

Items, order, parameter names and reference values follow
docs/m17-fitcheck/session-guide.md. Reference ("model") values are shown to
the user for orientation only; they are never recorded as measurements.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

FRONT_X_MM = 128.15  # model X of the plate front edge
FLOOR_Z_MM = 33.6  # floor plane is at Z = -33.6
UNDERSIDE_TO_FLOOR_MM = 46.8  # expected caster height = 46.8 - plate thickness
LR = (("left", "左"), ("right", "右"))


@dataclass(frozen=True)
class Field:
    key: str
    prompt: str
    kind: str  # pos | nonneg | signed | yn | ynna (yn or "-" = n/a) | choice | text | otext (optional text)
    choices: tuple = ()
    when: Optional[Callable] = None  # answers -> bool; None = always ask
    check: Optional[Callable] = None  # (value, answers, records) -> error | None


@dataclass(frozen=True)
class Step:
    id: str
    part: str
    item: Optional[int]  # verify-item number in the guide
    title: str
    how: str
    tool: str
    params: tuple  # ((recorded key, reference value text), ...)
    fields: tuple
    compute: Callable  # (answers, records) -> (derived, status|None, note|None)
    evidence: str = "measured"  # "measured" (instrument) or "observed" (visual)


def _r(x):
    return round(x, 3)


def _num(k, p):
    return Field(k, p + " [mm]", "pos")


def _nn(k, p):
    return Field(k, p + " [mm]", "nonneg")


def _yn(k, p):
    return Field(k, p + " (y/n)", "yn")


def _ynna(k, p):
    return Field(k, p + " (y/n。クランプしないなら - )", "ynna")


def _xdist(k, label):
    return _nn(k, f"{label}: プレート前縁からの距離")


def _ypos(k, label):
    return (
        _nn(k + "_off", f"{label}: 中心線からのずれ (0以上)"),
        Field(k + "_side", f"{label}: ずれの向き", "choice", LR, lambda a: a[k + "_off"] > 0),
    )


def _y(a, k):
    return _r(-a[k + "_off"] if a.get(k + "_side") == "right" else a[k + "_off"])


def _d(derived, status=None, note=None):
    return derived, status, note


def _c_slicer(a, rec):
    ok = all(abs(a[k] - ref) < 0.06 for k, ref in (("x", 40.0), ("y", 90.0), ("z", 49.0)))
    note = None if ok else "サイズ表示が 40.0 x 90.0 x 49.0 と異なります。印刷しないでください。"
    return _d({"slicer_readout_mm": [a["x"], a["y"], a["z"]]}, None, note)


def _c_pitch(a, rec):
    return _d(
        {
            "FRONT_SCREW_PITCH_X_MM": _r(a["xw"] - a["d"]),
            "FRONT_SCREW_PITCH_Y_MM": _r(a["yw"] - a["d"]),
        }
    )


def _c_battery(a, rec):
    return _d(
        {
            "BATTERY_BOX_X_MM": a["x"],
            "BATTERY_BOX_Y_MM": a["y"],
            "battery_centre_x_offset_mm": _r(FRONT_X_MM - (a["front"] + a["rear"]) / 2),
            "battery_centre_y_offset_mm": _y(a, "cy"),
            "battery_wiring_note": a["wiring"],
        }
    )


def _c_board(a, rec):
    return _d(
        {
            "BOARD_X_MM": a["x"],
            "BOARD_Y_MM": a["y"],
            "BOARD_THICKNESS_MM": a["t"],
            "BOARD_COMPONENT_H_MM": a["h"],
            "BOARD_CENTRE_X_MM": _r(FRONT_X_MM - a["cx"]),
            "BOARD_CENTRE_Y_MM": _y(a, "cy"),
        }
    )


def _c_connector(a, rec):
    return _d(
        {
            "CONNECTOR_X_MM": a["x"],
            "CONNECTOR_Y_MM": a["y"],
            "CONNECTOR_CENTRE_X_MM": _r(FRONT_X_MM - a["cx"]),
            "CONNECTOR_CENTRE_Y_MM": _y(a, "cy"),
        }
    )


def _c_caster_height(a, rec):
    thick = rec.get("b1_thickness", {}).get("derived", {}).get("PLATE_THICKNESS_MM")
    expected = _r(UNDERSIDE_TO_FLOOR_MM - (thick if thick is not None else 3.0))
    diff = _r(a["installed"] - expected)
    derived = {
        "caster_installed_height_mm": a["installed"],
        "caster_installed_height_expected_mm": expected,
        "caster_installed_height_difference_mm": diff,
        "CASTER_BRACKET_BOTTOM_MM": _r(a["h_bracket"] - FLOOR_Z_MM),
    }
    notes = []
    if abs(diff) > 0.05:
        notes.append(f"設置高さが期待値 {expected} と {diff:+} mm 異なります (確認値のみ。パラメータは変更しない)。")
    if thick is None:
        notes.append("プレート厚が未実測のため、期待値は暫定の厚さ 3.0 で計算しています。")
    return _d(derived, None, " ".join(notes) or None)


def _c_motor(a, rec):
    # Faces are signed from the axle line (+ ahead, - behind), so a block that
    # straddles the axle line (the model's own assumption) gives offset 0.
    return _d(
        {
            "MOTOR_X_MM": a["x"],
            "MOTOR_Y_MM": a["y"],
            "MOTOR_CENTRE_Y_MM[left]": a["left"],
            "MOTOR_CENTRE_Y_MM[right]": -a["right"],
            "motor_centre_x_offset_mm": _r((a["xf"] + a["xr"]) / 2),
        }
    )


def _c_caster(a, rec):
    return _d(
        {
            "CASTER_CENTRE_X_MM": _r(FRONT_X_MM - a["cx"]),
            "caster_centre_y_offset_mm": _y(a, "cy"),
            "CASTER_BRACKET_X_MM": a["bx"],
            "CASTER_BRACKET_Y_MM": a["by"],
        }
    )


def _c_ball(a, rec):
    if a["direct"]:
        d = a["diameter"]
        return _d({"caster_ball_diameter_mm": d, "CASTER_BALL_R_MM": _r(d / 2)})
    # Exposed height is not a diameter: the radius stays estimated.
    return _d(
        {"caster_ball_exposed_height_mm": a["exposed"]},
        "estimated",
        "直径は未実測。CASTER_BALL_R_MM は推定のまま (verify list に残す)。",
    )


def _screw_ok(v, a, rec):
    if v == "clamping":
        c = rec.get("b1_clamp", {})
        if c.get("status") != "skipped" and c.get("answers", {}).get("applicable") is False:
            return "クランプ位置を「検討しない」と答えています。--redo b1_clamp でやり直してください。"
        return None
    if v != "screwed":
        return None
    d = rec.get("b1_pitch", {})
    if d.get("status") == "measured":
        return None
    return "ネジ固定は項目1のピッチを実測済みの場合のみ選べます。"


def _c_clamp(a, rec):
    if not a["applicable"]:
        return _d({"clamp_edge_shape": None, "clamp_plate_thickness_mm": None}, "observed", "クランプ固定は検討しない (該当なし)。")
    return _d({"clamp_edge_shape": a["shape"], "clamp_plate_thickness_mm": {"left": a["t_left"], "right": a["t_right"]}})


_YN9 = (
    ("flat", "面は平らか"),
    ("free", "障害物(ネジ頭の突起・配線・段差)がないか"),
    ("access", "(クランプ時) クランプのジョーが入るか"),
    ("edge", "(クランプ時) 板の縁の形はクランプに適しているか"),
)
_PATCH_FIELDS = tuple(
    (_ynna if q in ("access", "edge") else _yn)(f"{q}_{side}", f"{'左' if side == 'left' else '右'}脚 {label}")
    for q, label in _YN9
    for side in ("left", "right")
)


def _c_patches(a, rec):
    return _d({k: v for k, v in a.items() if k != "photo"} | {"photo_ref": a["photo"]})


STEPS = (
    Step("a1_slicer", "A1", None, "スライサーのサイズ表示",
         "FlashPrint でスケールを 100000 % にし、表示された寸法を入力。40.0 x 90.0 x 49.0 以外なら印刷しない。",
         "スライサー", (("slicer_readout_mm", "40.0 x 90.0 x 49.0"),),
         (_num("x", "X"), _num("y", "Y"), _num("z", "Z")), _c_slicer, "observed"),
    Step("a1_postprint", "A1", None, "印刷後チェック",
         "冷ましてブリムとサポートを外してから確認する。", "目視",
         (("postprint_checks", "-"),),
         (_yn("feet_flat", "足の底面は平らか (平面でガタつき確認/直定規)"),
          _yn("window_clear", "窓は開いていて約16 x 28か"),
          _yn("no_layer_separation", "ポストに層間剥離はないか")),
         lambda a, rec: _d(dict(a)), "observed"),
    Step("a2_seat", "A2", None, "取り付け確認",
         "ボンドは付けず、前方プレート部に足を下にして置く (足中心は前縁から62.15後方、中心線の左右30)。",
         "目視", (("seat_checks", "-"),),
         (_yn("feet_flat", "両足が平らに載りガタつかないか"),
          _yn("no_battery_contact", "電池ボックスに接触していないか"),
          _yn("window_clear", "フレームの窓は上から見て塞がれていないか"),
          _yn("wiring_clear", "配線を押していないか")),
         lambda a, rec: _d(dict(a)), "observed"),
    Step("a2_gap", "A2", None, "電池ボックスとの実際の隙間 (おおよそ)",
         "定規でおおよその隙間を測る。", "定規", (("battery_gap_mm", "18.0 (推定の箱に対するモデル値)"),),
         (_nn("gap", "実際の隙間"),), lambda a, rec: _d({"battery_gap_mm": a["gap"]})),
    Step("a3_photos", "A3", None, "写真",
         "撮影したら y。撮影後に取り付けを外す。", "カメラ", (("photos_taken", "-"),),
         (_yn("top", "1. プレート全体の上面(取り付け状態)"),
          _yn("quarter", "2. 前方斜め(両足と電池ボックスの隙間)"),
          _yn("side", "3. 側面(プレート上のフレーム高さ)"),
          _yn("feet", "4. 各足の接触部のアップ"),
          _yn("contacts", "5. 触れている/ほぼ触れている箇所")),
         lambda a, rec: _d(dict(a)), "observed"),
    Step("b1_pitch", "B1", 1, "前方ネジ頭ピッチ",
         "ネジ頭1つの直径 d を測り、2つ並びの外縁間 W を前後(X)と左右(Y)で測る。ピッチ = W - d。",
         "ノギス",
         (("FRONT_SCREW_PITCH_X_MM", "約28 (推定)"), ("FRONT_SCREW_PITCH_Y_MM", "約20 (推定)")),
         (_num("d", "ネジ頭の直径 d"),
          Field("xw", "前後(X)の外縁間 W [mm]", "pos", check=lambda v, a, r: None if v > a["d"] else "W は d より大きい値にしてください"),
          Field("yw", "左右(Y)の外縁間 W [mm]", "pos", check=lambda v, a, r: None if v > a["d"] else "W は d より大きい値にしてください")),
         _c_pitch),
    Step("b1_endwidth", "B1", 7, "前後部の幅",
         "中心線に直角に縁から縁まで、前部と後部で1回ずつ測る。", "定規(届けばノギス)",
         (("PLATE_END_SECTION_WIDTH_MM[front]", "110.0 (推定)"), ("PLATE_END_SECTION_WIDTH_MM[rear]", "110.0 (推定)")),
         (_num("front", "前部の幅"), _num("rear", "後部の幅")),
         lambda a, rec: _d({"PLATE_END_SECTION_WIDTH_MM[front]": a["front"], "PLATE_END_SECTION_WIDTH_MM[rear]": a["rear"]})),
    Step("b1_thickness", "B1", 2, "プレート厚",
         "ネジ・テープ・配線のない縁にジョーを当てて測る。", "ノギス",
         (("PLATE_THICKNESS_MM", "3.0 (暫定)"),),
         (_num("v", "プレート厚"),), lambda a, rec: _d({"PLATE_THICKNESS_MM": a["v"]})),
    Step("b1_patches", "B1", 9, "足の設置面 (目視・触診)",
         "前縁から52.15〜72.15後方、中心線から左右22〜38の2か所を点検する。写真も撮る。",
         "目視", (("foot_patch_inspection", "-"),),
         _PATCH_FIELDS + (Field("photo", "写真の参照 (任意。Enterで省略)", "otext"),),
         _c_patches, "observed"),
    Step("b1_clamp", "B1", 9, "クランプ位置の縁形状と板厚",
         "クランプ位置の板の縁の形を言葉で書き、板厚をノギスで測る。", "ノギス/目視",
         (("clamp_edge_shape", "-"), ("clamp_plate_thickness_mm", "-")),
         (_yn("applicable", "クランプ固定を検討するか (n なら以降は省略)"),
          Field("shape", "板の縁の形 (言葉で)", "text", when=lambda a: a["applicable"]),
          Field("t_left", "左のクランプ位置の板厚 [mm]", "pos", when=lambda a: a["applicable"]),
          Field("t_right", "右のクランプ位置の板厚 [mm]", "pos", when=lambda a: a["applicable"])),
         _c_clamp),
    Step("b1_fixing", "B1", 9, "固定方法の決定",
         "固定方法を1つ選ぶ (ネジ固定は項目1のピッチ実測済みのときのみ。足にはまだ穴がない)。",
         "判断", (("fixing_decision", "-"),),
         (Field("method", "固定方法", "choice", (("bonding", "接着"), ("clamping", "クランプ"), ("screwed", "ネジ固定")), check=_screw_ok),
          _yn("feasible", "この足の位置でその方法は実行可能か"),
          Field("blocker", "何が妨げるか", "text", when=lambda a: not a["feasible"])),
         lambda a, rec: _d(dict(a)), "observed"),
    Step("b2_battery", "B2", 3, "電池ボックス",
         "外形(ストラップ除く)のXY寸法、前面・後面までのプレート前縁からの距離(平均で換算)、中心線からのずれ、マウント側に出ている配線を記録する。",
         "ノギス/定規",
         (("BATTERY_BOX_X_MM", "56.0 (推定)"), ("BATTERY_BOX_Y_MM", "92.0 (推定)"),
          ("battery_centre_x_offset_mm", "0"), ("battery_centre_y_offset_mm", "0"),
          ("battery_wiring_note", "-")),
         (_num("x", "X方向(前後)寸法"), _num("y", "Y方向(左右)寸法"),
          _xdist("front", "箱の前面"),
          Field("rear", "箱の後面: プレート前縁からの距離 [mm]", "nonneg", check=lambda v, a, r: None if v >= a["front"] else "後面は前面より後ろ (距離が大きい) のはずです"))
         + _ypos("cy", "箱の中心")
         + (Field("wiring", "マウント側に出ている配線 (なければ Enter)", "otext"),),
         _c_battery),
    Step("b2_battery_h", "B2", 8, "電池ボックスの高さ",
         "プレート上面から箱本体の上面まで。ストラップの出っ張りは別に測る。", "ノギス(デプスバー)/定規",
         (("BATTERY_BOX_H_MM", "26.0 (推定)"), ("STRAP_PROUD_MM", "0.5 (推定)")),
         (_num("h", "箱の高さ(ストラップ除く)"), _nn("strap", "ストラップが箱上面から出る高さ")),
         lambda a, rec: _d({"BATTERY_BOX_H_MM": a["h"], "STRAP_PROUD_MM": a["strap"]})),
    Step("b2_board", "B2", 4, "制御ボード",
         "前方(長い)プレート部、電池ボックスの先。外縁のXY寸法、板厚(基板のみ・縁で)、最も高い部品の高さ(基板上面から)、中心位置。",
         "ノギス/定規",
         (("BOARD_X_MM", "51.0"), ("BOARD_Y_MM", "21.0"), ("BOARD_THICKNESS_MM", "1.6"),
          ("BOARD_COMPONENT_H_MM", "3.5"), ("BOARD_CENTRE_X_MM", "86.0"), ("BOARD_CENTRE_Y_MM", "-8.0")),
         (_num("x", "X寸法"), _num("y", "Y寸法"), _num("t", "基板の厚み"), _num("h", "部品の高さ(基板上面から)"),
          _xdist("cx", "ボード中心")) + _ypos("cy", "ボード中心"),
         _c_board),
    Step("b2_connector", "B2", 4, "コネクタブロック (橙色)",
         "ボードの脇。XY寸法と中心位置。", "ノギス/定規",
         (("CONNECTOR_X_MM", "14.0"), ("CONNECTOR_Y_MM", "12.0"),
          ("CONNECTOR_CENTRE_X_MM", "45.0"), ("CONNECTOR_CENTRE_Y_MM", "32.0")),
         (_num("x", "X寸法"), _num("y", "Y寸法"), _xdist("cx", "コネクタ中心")) + _ypos("cy", "コネクタ中心"),
         _c_connector),
    Step("b2_connector_h", "B2", 8, "コネクタブロックの高さ",
         "プレート上面からブロック上面まで。", "ノギス(デプスバー)/定規",
         (("CONNECTOR_H_MM", "9.0"),),
         (_num("h", "高さ"),), lambda a, rec: _d({"CONNECTOR_H_MM": a["h"]})),
    Step("b3_motor_bottom", "B3", 5, "モーターブロック下面 (ロボットを車輪とキャスターで立てた状態)",
         "平らな台の上で、ブロック下面の台からの高さ h_floor を測る。MOTOR_BOTTOM_MM = h_floor - 33.6。",
         "定規", (("MOTOR_BOTTOM_MM", "-14.0"),),
         (_nn("h_floor", "h_floor (下面の台からの高さ)"),),
         lambda a, rec: _d({"MOTOR_BOTTOM_MM": _r(a["h_floor"] - FLOOR_Z_MM)})),
    Step("b3_caster_height", "B3", 6, "キャスターの高さ (立てた状態)",
         "設置高さ: プレート下面から床接触点まで。ブラケット下面の台からの高さ h_bracket。CASTER_BRACKET_BOTTOM_MM = h_bracket - 33.6。",
         "定規",
         (("caster_installed_height_mm", "43.8 (期待値。確認値)"), ("CASTER_BRACKET_BOTTOM_MM", "-16.0")),
         (_num("installed", "設置高さ (プレート下面から床まで)"), _nn("h_bracket", "h_bracket (ブラケット下面の台からの高さ)")),
         _c_caster_height),
    Step("b3_motor", "B3", 5, "モーター/ギアボックスブロック (ロボットを傾けて)",
         "外形のXY寸法、中心線から各ブロック中心までの距離(左右とも)、車軸線から前面・後面までの距離 (前=+、後ろ=-。平均で換算)。車軸線をまたぐなら前面は+、後面は-。",
         "ノギス/定規",
         (("MOTOR_X_MM", "32.0"), ("MOTOR_Y_MM", "22.0"), ("MOTOR_CENTRE_Y_MM[left]", "38.0"),
          ("MOTOR_CENTRE_Y_MM[right]", "-38.0"), ("motor_centre_x_offset_mm", "0")),
         (_num("x", "X寸法"), _num("y", "Y寸法"), _num("left", "左ブロック: 中心線から中心まで"),
          _num("right", "右ブロック: 中心線から中心まで"),
          Field("xf", "車軸線からブロック前面まで (前=+, 後ろ=-) [mm]", "signed"),
          Field("xr", "車軸線からブロック後面まで (前=+, 後ろ=-) [mm]", "signed",
                check=lambda v, a, r: None if v <= a["xf"] else "後面は前面より後ろ (値が小さい) のはずです")),
         _c_motor),
    Step("b3_caster", "B3", 6, "キャスター (ロボットを傾けて)",
         "プレート前縁から中心までの距離、中心線からのずれ、ブラケットのXY寸法。", "ノギス/定規",
         (("CASTER_CENTRE_X_MM", "95.0"), ("caster_centre_y_offset_mm", "0"),
          ("CASTER_BRACKET_X_MM", "16.0"), ("CASTER_BRACKET_Y_MM", "16.0")),
         (_xdist("cx", "キャスター中心"),) + _ypos("cy", "キャスター中心")
         + (_num("bx", "ブラケットX寸法"), _num("by", "ブラケットY寸法")),
         _c_caster),
    Step("b3_caster_ball", "B3", 6, "キャスターボール径",
         "ノギスが赤道に届くなら直径を直接測る。届かないなら下に出ている高さを測り、定規入りで接写する (その場合は推定扱い)。",
         "ノギス", (("CASTER_BALL_R_MM", "20.0 (直径)"),),
         (_yn("direct", "ノギスでボールの赤道(直径)を直接測れたか"),
          Field("diameter", "ボール直径 [mm]", "pos", when=lambda a: a["direct"]),
          Field("exposed", "ブラケット下に出ている高さ [mm]", "pos", when=lambda a: not a["direct"]),
          Field("photo", "定規入りの接写写真を撮ったか (y/n)", "yn", when=lambda a: not a["direct"])),
         _c_ball),
    Step("b3_caster_attach", "B3", 6, "キャスターの取り付け方",
         "固定方法を記録し写真に残す。ブラケットとプレートの間のスペーサー/隙間も書く。", "目視",
         (("caster_attachment", "-"),),
         (Field("attachment", "固定方法 (ネジ/テープ/接着など)", "text"),
          Field("gap", "ブラケットとプレートの間のスペーサー/隙間 (なければ「なし」)", "text")),
         lambda a, rec: _d(dict(a)), "observed"),
    Step("c_feel", "C", None, "取り付け感触",
         "取り付けたときの感触を1つ選ぶ。", "感覚", (("mount_feel", "-"),),
         (Field("feel", "感触", "choice", (("rocking", "ガタつく"), ("solid", "しっかり"), ("interfering", "干渉する"))),),
         lambda a, rec: _d(dict(a)), "observed"),
)

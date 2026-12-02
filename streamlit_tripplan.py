import streamlit as st
import pandas as pd
import re

# ---------------------------------------------------------
# 0. 페이지 설정 및 세션 상태 안전 초기화
# ---------------------------------------------------------
st.set_page_config(page_title="해온시 AI 맞춤 여행 플래너", page_icon="🧭", layout="wide")

for key, default_val in [
    ("is_preset", False),
    ("plan_result", None),
    ("plan_stats", {"재고 부족/매진": 0, "휴무/미운영": 0, "비선호 태그": 0, "예산 초과": 0}),
    ("selected_accom", None),
    ("unavailable_musts", []),
    ("kept_musts", []),
    ("skipped_must_names", []),
    ("budget_over_musts", []),
    ("override_skip_musts", False),
    ("override_start_date", None),
    ("override_end_date", None),
]:
    if key not in st.session_state:
        st.session_state[key] = default_val

@st.cache_data
def load_data():
    df = pd.read_csv("products.csv")
    df["tag_list"] = df["tags"].fillna("").apply(lambda x: [t.strip() for t in x.split(",") if t.strip()])
    return df

df = load_data()

# ---------------------------------------------------------
# 1. area_travel.md 기반 이동시간 및 상시 운영시간 정의
# ---------------------------------------------------------
TRAVEL_MATRIX = {
    ("해온공항", "신도심"): 30, ("해온공항", "항구"): 50, ("해온공항", "구시가"): 55,
    ("해온공항", "스타디움지구"): 55, ("해온공항", "온천마을"): 100,
    ("구시가", "구시가"): 10, ("구시가", "항구"): 15, ("구시가", "신도심"): 25,
    ("구시가", "스타디움지구"): 40, ("구시가", "온천마을"): 90,
    ("항구", "항구"): 10, ("항구", "신도심"): 20, ("항구", "스타디움지구"): 35,
    ("항구", "온천마을"): 80,
    ("신도심", "신도심"): 10, ("신도심", "스타디움지구"): 25, ("신도심", "온천마을"): 70,
    ("스타디움지구", "스타디움지구"): 10, ("스타디움지구", "온천마을"): 100,
    ("온천마을", "온천마을"): 10,
}

def get_travel_info(area1, area2, hour=12):
    if not area1 or not area2:
        return 15, "시내 트램"
    mins = TRAVEL_MATRIX.get((area1, area2), TRAVEL_MATRIX.get((area2, area1), 25))
    note = "시내 트램/도보"
    if area1 == "해온공항" or area2 == "해온공항":
        note = "공항철도+트램"
    elif area1 == "온천마을" or area2 == "온천마을":
        if hour >= 19:
            note = "⚠️ 온천버스 막차(19:00) 종료 → 택시(약 9만원, 예산 외)"
        else:
            note = "온천마을 버스(1시간 간격)"
    elif area1 == area2:
        note = "동일 권역 내 도보/트램"
    return mins, note

ALWAYS_OPEN_HOURS = {
    "TK-107": (10, 17), "TK-109": (9, 21), "TK-112": (10, 17), "TK-119": (10, 17),
    "TK-124": (9, 21), "TK-132": (10, 19), "TK-134": (10, 20), "TK-138": (10, 18),
    "TK-141": (10, 21), "TK-143": (9, 15), "TK-147": (10, 17),
}

ALL_DATES = ["2026-12-17", "2026-12-18", "2026-12-19", "2026-12-20", "2026-12-21"]
DATE_META = {
    "2026-12-17": {"label": "12월 17일 (목)", "dow": "목", "stock_col": "stock_1217"},
    "2026-12-18": {"label": "12월 18일 (금)", "dow": "금", "stock_col": "stock_1218"},
    "2026-12-19": {"label": "12월 19일 (토)", "dow": "토", "stock_col": "stock_1219"},
    "2026-12-20": {"label": "12월 20일 (일)", "dow": "일", "stock_col": "stock_1220"},
    "2026-12-21": {"label": "12월 21일 (월)", "dow": "월", "stock_col": "stock_1221"},
}

def time_to_min(t_str):
    h, m = map(int, t_str.split(":"))
    return h * 60 + m

def min_to_time(total_m):
    h = (total_m // 60) % 24
    m = total_m % 60
    return f"{h:02d}:{m:02d}"

def is_available_on_date(row, date_str, pax):
    meta = DATE_META[date_str]
    closed = str(row["closed_dates"]) if pd.notna(row["closed_dates"]) else ""
    if date_str in [c.strip() for c in closed.split(";")]:
        return False, "휴무일"
    open_days = str(row["open_days"])
    if open_days == "12/20만":
        if date_str != "2026-12-20":
            return False, "12/20(일) 당일 한정 상품"
    elif meta["dow"] not in open_days:
        return False, f"미운영 요일({open_days}만 운영)"
    stock = row[meta["stock_col"]]
    if pd.isna(stock) or stock < pax:
        return False, f"재고 부족/매진(잔여 {0 if pd.isna(stock) else int(stock)}명)"
    return True, "예약 가능"

def get_trip_dates(s_date, e_date):
    s_idx = ALL_DATES.index(s_date)
    e_idx = ALL_DATES.index(e_date)
    if e_idx < s_idx:
        e_idx = s_idx
    return ALL_DATES[s_idx:e_idx + 1]

def find_alternative_dates_for_product(row, pax):
    ok_dates = []
    for d in ALL_DATES:
        ok, _ = is_available_on_date(row, d, pax)
        if ok:
            ok_dates.append(d)
    return ok_dates

def get_product_time_window(row, date_str, trip_dates):
    st = str(row["start_times"]).strip()
    pid = str(row["product_id"]).strip()
    dur = int(row["duration_min"]) if pd.notna(row["duration_min"]) and int(row["duration_min"]) > 0 else 90
    if dur >= 1440:
        dur = 120

    is_first_day = (date_str == trip_dates[0])
    is_last_day = (date_str == trip_dates[-1])
    earliest_m = 11 * 60 + 30 if is_first_day else 7 * 60
    latest_m = 14 * 60 + 30 if is_last_day else 23 * 60 + 30

    if st == "상시":
        open_h, last_entry_h = ALWAYS_OPEN_HOURS.get(pid, (10, 17))
        cand_starts = [h * 60 for h in range(open_h, last_entry_h + 1)]
    elif "~" in st:
        p1, _ = st.split("~")
        cand_starts = [time_to_min(p1)]
    else:
        cand_starts = [time_to_min(t.strip()) for t in st.split(";")]

    for sm in cand_starts:
        em = sm + dur
        if sm >= earliest_m and em <= latest_m:
            return sm, em
    sm = cand_starts[0]
    return sm, sm + dur

# ---------------------------------------------------------
# 사이드바
# ---------------------------------------------------------
with st.sidebar:
    st.header("🏢 B2B/B2C 솔루션 개요")
    st.info(
        "**예산 및 동선 설계 특징:**\n"
        "- **예산 엄격 준수:** 숙소·투어·티켓·식당 합계가 예산을 넘지 않도록 배정하고, 부족 시 **일정 없음**으로 비워둠\n"
        "- **예산 추가 선택 허용:** 비워진 슬롯에서도 드롭다운으로 원하는 유료 상품을 직접 추가 가능\n"
        "- **이동 구간 분리:** `도착 → 이동 → 상품 → 이동 → 상품` 순 타임라인 제공"
    )
    if st.button("📌 예시 시나리오 자동 입력 (성인 남성 2명)", use_container_width=True):
        st.session_state.is_preset = True
        st.session_state.plan_result = None
        st.session_state.unavailable_musts = []
        st.session_state.kept_musts = []
        st.session_state.skipped_must_names = []
        st.session_state.budget_over_musts = []
        st.session_state.override_skip_musts = False
        st.session_state.override_start_date = None
        st.session_state.override_end_date = None
        st.rerun()

preset = st.session_state.is_preset

# ---------------------------------------------------------
# 메인 UI
# ---------------------------------------------------------
st.title("🧭 해온시 AI 맞춤형 여행 플래너")
st.caption("예산 한도 내에서 3일 일정을 최대한 채우되, 예산이 부족한 시간은 비워두고 원하는 상품을 직접 추가할 수 있습니다.")

tab_ai, tab_area, tab_explore = st.tabs([
    "✨ 1. AI 맞춤 여행 추천",
    "🗺️ 지역별 이동시간 & 교통 안내",
    "📋 전체 상품 재고/운영 현황"
])

with tab_ai:
    # STEP 1. 여행 일정, 인원, 예산, 동선 선호도 선택
    st.subheader("Step 1. 여행 일정, 인원 및 예약 예산 설정")
    
    default_s_idx = ALL_DATES.index(st.session_state.override_start_date) if st.session_state.override_start_date in ALL_DATES else 2
    default_e_idx = ALL_DATES.index(st.session_state.override_end_date) if st.session_state.override_end_date in ALL_DATES else 4

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        start_date = st.selectbox("출발일", ALL_DATES, index=default_s_idx)
        start_point = st.selectbox("첫날 도착(출발) 지점", ["해온공항 (11:00 도착)", "신도심 (11:00 도착)"], index=0)
    with c2:
        end_options = [d for d in ALL_DATES if d >= start_date]
        end_default = end_options.index(st.session_state.override_end_date) if st.session_state.override_end_date in end_options else len(end_options) - 1
        end_date = st.selectbox("종료일", end_options, index=end_default)
        pax = st.number_input("여행 인원 (명)", min_value=1, max_value=6, value=2)
    with c3:
        total_budget = st.number_input(
            "예약 총 예산 한도 (원)",
            min_value=50000, max_value=3000000, value=450000, step=50000,
            help="숙소, 투어, 티켓, 식당 예약 금액만 포함됩니다. 예산 소진 시 남은 슬롯은 비워둡니다."
        )
        luggage_keep = st.checkbox("숙소 체크인 전/후 짐 보관 이용", value=True)
    with c4:
        travel_pref = st.selectbox(
            "🚆 장소 이동시간 선호도",
            [
                "🚶 이동 최소화 (동일/인접 권역 우선, 장거리 감점)",
                "⚖️ 균형 잡힌 동선 (취향과 이동 시간 균형)",
                "🗺️ 이동 많아도 괜찮음 (취향·평점 최우선)"
            ],
            index=0
        )

    trip_dates = get_trip_dates(start_date, end_date)
    stay_dates = trip_dates[:-1] if len(trip_dates) > 1 else []
    st.caption(f"💡 선택 일정: **{DATE_META[start_date]['label']} 11:00 ~ {DATE_META[end_date]['label']} 15:00** ({len(stay_dates)}박 {len(trip_dates)}일) | 예산에는 **숙소·투어·티켓·식당 예약금**만 포함됩니다.")
    st.divider()

    # STEP 2. 숙소 형태 및 거점 지역 선택
    st.subheader("Step 2. 숙소 형태 및 거점 지역 선택")
    accom_df = df[df["category"] == "숙소"].copy()
    
    sc1, sc2, sc3 = st.columns([1, 1, 2])
    with sc1:
        selected_accom_type = st.selectbox(
            "선호 숙소 형태",
            ["상관없음", "호텔", "료칸", "전통가옥", "레지던스", "캡슐/게스트하우스"],
            index=1 if preset else 0
        )
    with sc2:
        selected_accom_area = st.selectbox(
            "선호 숙소 지역",
            ["상관없음", "신도심", "항구", "구시가", "스타디움지구", "온천마을"],
            index=0
        )
    with sc3:
        filtered_accom = accom_df.copy()
        if selected_accom_type != "상관없음":
            if selected_accom_type == "캡슐/게스트하우스":
                filtered_accom = filtered_accom[filtered_accom["tags"].str.contains("캡슐|게스트하우스")]
            else:
                filtered_accom = filtered_accom[filtered_accom["tags"].str.contains(selected_accom_type)]
        if selected_accom_area != "상관없음":
            filtered_accom = filtered_accom[filtered_accom["area"] == selected_accom_area]

        valid_accoms = []
        for _, r in filtered_accom.iterrows():
            if not stay_dates:
                valid_accoms.append(r.to_dict())
            elif all(is_available_on_date(r, d, 1)[0] for d in stay_dates):
                valid_accoms.append(r.to_dict())

        if valid_accoms:
            accom_options = [
                f"{r['name']} [{r['area']}] - 1박 {r['price']:,}원 ({r['start_times']})"
                for r in valid_accoms
            ]
            chosen_idx = st.selectbox(
                f"예약 가능한 추천 숙소 ({len(stay_dates)}박 연속 재고 확보됨)",
                range(len(accom_options)),
                format_func=lambda idx: accom_options[idx]
            )
            chosen_accom_dict = valid_accoms[chosen_idx]
        else:
            st.warning("선택한 조건에 연속 숙박 가능한 재고가 없습니다. 형태나 지역을 '상관없음'으로 변경해보세요.")
            chosen_accom_dict = None

    st.divider()

    # STEP 3. 필수 포함 항목 및 선호/비선호 선택
    st.subheader("Step 3. 필수 포함 항목 및 취향(선호/비선호) 설정")
    all_tags = sorted(list({tag for tags in df["tag_list"] for tag in tags}))
    
    tc1, tc2, tc3 = st.columns(3)
    with tc1:
        must_products = df[df["category"].isin(["투어", "티켓"])]["name"].tolist()
        default_must = ["해온FC vs 항도유나이티드 홈경기 일반석", "홈경기 응원석+머플러 패키지"] if preset else []
        selected_must = st.multiselect(
            "⭐ 필수 포함 프로그램 (시간·예산 최우선 고정)",
            options=must_products,
            default=default_must
        )
    with tc2:
        default_pref = ["축구", "경기관람", "액티비티", "고기", "치킨"] if preset else ["음식", "체험"]
        pref_tags = st.multiselect(
            "👍 선호 키워드 (가점 부여)",
            options=all_tags,
            default=[t for t in default_pref if t in all_tags]
        )
    with tc3:
        default_avoid = ["박물관", "유적", "전시"] if preset else []
        avoid_tags = st.multiselect(
            "👎 비선호 키워드 (일정에서 자동 제외)",
            options=all_tags,
            default=[t for t in default_avoid if t in all_tags]
        )

    generate_btn = st.button("🚀 예산·동선 맞춤 AI 여행 플랜 생성하기", type="primary", use_container_width=True)

    # ---------------------------------------------------------
    # 2-Pass 앵커 스케줄링 함수
    # ---------------------------------------------------------
    def build_schedule(active_dates, active_stay_dates, active_must_list):
        excluded_reasons = {"재고 부족/매진": 0, "휴무/미운영": 0, "비선호 태그": 0, "예산 초과": 0}
        budget_over_musts = []

        # 이동시간 최소화 옵션 가중치 강화 검증
        if "최소화" in travel_pref:
            dist_weight = 2.0   # 이동시간 1분당 -2.0점 감점 (동일 권역/인접 권역 최우선 선택)
        elif "균형" in travel_pref:
            dist_weight = 0.7
        else:
            dist_weight = 0.05  # 이동 많아도 괜찮음 (취향·평점 우선)

        nights = len(active_stay_dates)
        accom_cost = int(chosen_accom_dict["price"] * nights) if (chosen_accom_dict and nights > 0) else 0
        running_cost = accom_cost

        anchored_items = []
        used_ids = set()

        # =========================================================
        # [PASS 1] 유효한 필수 선택 항목을 실제 운영시간·날짜에 최우선 고정
        # =========================================================
        for m_name in active_must_list:
            m_rows = df[df["name"] == m_name]
            if m_rows.empty:
                continue
            m_row = m_rows.iloc[0]
            item_cost = int(m_row["price"] * pax)

            if running_cost + item_cost > total_budget:
                excluded_reasons["예산 초과"] += 1
                budget_over_musts.append(m_name)
                continue

            for d_str in active_dates:
                ok, _ = is_available_on_date(m_row, d_str, pax)
                if not ok:
                    continue
                sm, em = get_product_time_window(m_row, d_str, active_dates)
                
                overlap = any(
                    (ad == d_str) and not (em <= asm or sm >= aem)
                    for ad, asm, aem, _ in anchored_items
                )
                if not overlap:
                    day_idx = active_dates.index(d_str) + 1
                    alt_fee = m_row["fee_note"] if pd.notna(m_row["fee_note"]) else "없음"
                    opt_label = f"[{m_row['category']}] {m_row['name']} | {m_row['area']} | {item_cost:,}원 (현장별도: {alt_fee})"
                    empty_opt = f"[빈 일정] ⏸️ 일정 없음 (자유시간 / 휴식) | {m_row['area']} | 0원 (현장별도: 없음)"
                    
                    anchored_items.append((d_str, sm, em, {
                        "row_type": "activity",
                        "date_str": d_str,
                        "start_min": sm,
                        "end_min": em,
                        "날짜": DATE_META[d_str]["label"],
                        "시각": f"{min_to_time(sm)} ~ {min_to_time(em)}",
                        "구분": f"⭐ {day_idx}일차 필수 일정",
                        "선택상품": opt_label,
                        "도착지역": m_row["area"],
                        "금액": item_cost,
                        "대안목록": [opt_label, empty_opt],
                        "default_idx": 0,
                        "is_must": True
                    }))
                    used_ids.add(m_row["product_id"])
                    running_cost += item_cost
                    break

        # =========================================================
        # [PASS 2] 전체 3일 일정을 최대한 채우되, 예산 초과 시 '일정 없음'으로 비워둠
        # =========================================================
        candidates = df[df["category"].isin(["투어", "티켓", "맛집"])].copy()
        avoid_mask = candidates["tag_list"].apply(lambda tags: any(t in avoid_tags for t in tags))
        excluded_reasons["비선호 태그"] = int(avoid_mask.sum())
        candidates = candidates[~avoid_mask].copy()

        def calc_base_score(row):
            score = float(row["rating"]) * 10.0
            for t in row["tag_list"]:
                if t in pref_tags:
                    score += 30.0
            return score

        candidates["base_score"] = candidates.apply(calc_base_score, axis=1)

        # 숙소 체크인/아웃 시간 미리 계산하여 직전 위치 추적에 반영
        accom_area = chosen_accom_dict["area"] if chosen_accom_dict else "신도심"
        ci_min = 15 * 60
        if chosen_accom_dict:
            ci_str = str(chosen_accom_dict["start_times"]).replace("체크인 ", "").strip()
            if ":" in ci_str:
                ci_min = time_to_min(ci_str)

        base_slots = []
        for idx_d, d_str in enumerate(active_dates):
            if idx_d == 0:
                base_slots.extend([
                    (d_str, "12:00", "13:15", "1일차 점심", ["맛집"]),
                    (d_str, "13:30", "14:50", "1일차 오후 액티비티 1", ["투어", "티켓"]),
                    (d_str, "15:30", "17:15", "1일차 오후 액티비티 2", ["투어", "티켓"]),
                    (d_str, "17:45", "19:15", "1일차 저녁", ["맛집"]),
                    (d_str, "19:45", "21:30", "1일차 야간 체험", ["투어", "티켓", "맛집"]),
                ])
            elif idx_d == len(active_dates) - 1:
                base_slots.extend([
                    (d_str, "09:00", "10:30", f"{idx_d+1}일차 오전 산책/체험", ["투어", "티켓"]),
                    (d_str, "11:15", "12:30", f"{idx_d+1}일차 점심", ["맛집"]),
                    (d_str, "13:00", "14:15", f"{idx_d+1}일차 마무리 투어/카페", ["투어", "티켓", "맛집"]),
                ])
            else:
                base_slots.extend([
                    (d_str, "09:30", "11:30", f"{idx_d+1}일차 오전 액티비티", ["투어", "티켓"]),
                    (d_str, "12:00", "13:30", f"{idx_d+1}일차 점심", ["맛집"]),
                    (d_str, "14:00", "16:30", f"{idx_d+1}일차 오후 액티비티", ["투어", "티켓"]),
                    (d_str, "17:30", "19:00", f"{idx_d+1}일차 저녁", ["맛집"]),
                    (d_str, "19:30", "21:30", f"{idx_d+1}일차 야간 체험/뒤풀이", ["투어", "티켓", "맛집"]),
                ])

        filled_items = []
        for date_str, s_time, e_time, slot_name, allowed_cats in base_slots:
            sm = time_to_min(s_time)
            em = time_to_min(e_time)

            conflict = any(
                (ad == date_str) and not (em <= asm or sm >= aem)
                for ad, asm, aem, _ in anchored_items
            )
            if conflict:
                continue

            slot_h = int(s_time.split(":")[0])
            
            # 직전 위치(ref_area) 정확히 추적 (체크인/체크아웃 포함)
            prior_locs = []
            if date_str == active_dates[0]:
                start_a = "해온공항" if "해온공항" in start_point else "신도심"
                prior_locs.append((11 * 60, start_a))
                if len(active_stay_dates) > 0 and sm >= ci_min:
                    prior_locs.append((ci_min, accom_area))
            elif date_str == active_dates[-1] and len(active_stay_dates) > 0:
                prior_locs.append((8 * 60, accom_area))
                if sm >= 11 * 60:
                    prior_locs.append((10 * 60 + 40, accom_area))
            else:
                prior_locs.append((8 * 60, accom_area))

            for ad, asm, _, aitem in anchored_items:
                if ad == date_str and asm < sm:
                    prior_locs.append((asm, aitem["도착지역"]))
            for fitem in filled_items:
                if fitem["date_str"] == date_str and fitem["start_min"] < sm and fitem["금액"] > 0:
                    prior_locs.append((fitem["start_min"], fitem["도착지역"]))

            prior_locs.sort(key=lambda x: x[0])
            ref_area = prior_locs[-1][1]

            valid_pool = []
            for _, r in candidates.iterrows():
                if r["category"] not in allowed_cats:
                    continue
                ok, reason = is_available_on_date(r, date_str, pax)
                if not ok:
                    if "재고" in reason:
                        excluded_reasons["재고 부족/매진"] += 1
                    else:
                        excluded_reasons["휴무/미운영"] += 1
                    continue

                st = str(r["start_times"]).strip()
                pid = str(r["product_id"]).strip()
                time_bonus = 0

                if st == "상시":
                    open_h, last_entry_h = ALWAYS_OPEN_HOURS.get(pid, (10, 17))
                    if not (open_h <= slot_h <= last_entry_h):
                        continue
                    time_bonus = 10
                elif "~" in st:
                    p1, p2 = st.split("~")
                    open_h = int(p1.split(":")[0])
                    close_h = int(p2.split(":")[0])
                    if close_h < open_h:
                        close_h += 24
                    if not (open_h <= slot_h <= close_h - 1):
                        continue
                    time_bonus = 20
                else:
                    starts = [int(t.split(":")[0]) for t in st.split(";")]
                    if any(abs(sh - slot_h) <= 1 for sh in starts):
                        time_bonus = 50
                    else:
                        continue

                move_min, transit_note = get_travel_info(ref_area, r["area"], slot_h)
                bus_penalty = -150 if ("막차" in transit_note) else 0
                dup_penalty = -800 if pid in used_ids else 0

                total_sc = r["base_score"] + time_bonus - (move_min * dist_weight) + bus_penalty + dup_penalty
                valid_pool.append((total_sc, move_min, transit_note, r.to_dict()))

            valid_pool.sort(key=lambda x: x[0], reverse=True)

            # 드롭다운 후보군 생성:
            # 1) 예산 초과 여부와 무관하게 해당 시간대에 이용 가능한 모든 유료 상품 후보를 드롭다운에 포함 (사용자가 예산 추가 시 선택 가능)
            # 2) '[빈 일정] ⏸️ 일정 없음 (자유시간 / 휴식) | 지역 | 0원' 항상 포함
            empty_option_label = f"[빈 일정] ⏸️ 일정 없음 (자유시간 / 휴식) | {ref_area} | 0원 (현장별도: 없음)"
            alt_options = [empty_option_label]
            
            for _, m_min, t_note, alt_r in valid_pool:
                alt_cost = int(alt_r["price"] * pax)
                alt_fee = alt_r["fee_note"] if pd.notna(alt_r["fee_note"]) else "없음"
                alt_options.append(
                    f"[{alt_r['category']}] {alt_r['name']} | {alt_r['area']} (이동 {m_min}분) | {alt_cost:,}원 (현장별도: {alt_fee})"
                )

            # 자동 배정: 예산 범위 내의 최적 상품이 있으면 선택, 예산이 부족하면 '일정 없음(0원)'으로 비워둠
            chosen_opt = empty_option_label
            chosen_area = ref_area
            chosen_cost = 0
            default_dropdown_idx = 0

            for pool_idx, (best_sc, move_min, transit_note, best_row) in enumerate(valid_pool):
                item_cost = int(best_row["price"] * pax)
                if best_row["product_id"] not in used_ids and (running_cost + item_cost <= total_budget):
                    used_ids.add(best_row["product_id"])
                    running_cost += item_cost
                    chosen_opt = alt_options[pool_idx + 1]
                    chosen_area = best_row["area"]
                    chosen_cost = item_cost
                    default_dropdown_idx = pool_idx + 1
                    break
            else:
                if valid_pool:
                    excluded_reasons["예산 초과"] += 1

            filled_items.append({
                "row_type": "activity",
                "date_str": date_str,
                "start_min": sm,
                "end_min": em,
                "날짜": DATE_META[date_str]["label"],
                "시각": f"{s_time} ~ {e_time}",
                "구분": slot_name,
                "선택상품": chosen_opt,
                "도착지역": chosen_area,
                "금액": chosen_cost,
                "대안목록": alt_options,
                "default_idx": default_dropdown_idx,
                "is_must": False
            })

        # =========================================================
        # [PASS 3] 도착 / 숙소 체크인(숙박비 반영)·아웃 / 출발 이벤트 추가
        # =========================================================
        start_area = "해온공항" if "해온공항" in start_point else "신도심"
        accom_name = chosen_accom_dict["name"] if chosen_accom_dict else "숙소"
        accom_fee_txt = chosen_accom_dict["fee_note"] if (chosen_accom_dict and pd.notna(chosen_accom_dict["fee_note"])) else "없음"

        milestone_items = [
            {
                "row_type": "milestone",
                "date_str": active_dates[0],
                "start_min": 11 * 60,
                "end_min": 11 * 60 + 15,
                "날짜": DATE_META[active_dates[0]]["label"],
                "시각": "11:00 ~ 11:15",
                "구분": "🚩 여행 시작 (도착)",
                "선택상품": f"{start_area} 도착 및 여행 시작",
                "도착지역": start_area,
                "금액": 0,
                "현장별도": "없음",
                "대안목록": [],
                "default_idx": 0,
                "is_must": False
            },
            {
                "row_type": "milestone",
                "date_str": active_dates[-1],
                "start_min": 15 * 60,
                "end_min": 15 * 60 + 15,
                "날짜": DATE_META[active_dates[-1]]["label"],
                "시각": "15:00 ~ 15:15",
                "구분": "🏁 여행 종료 (출발)",
                "선택상품": f"{start_area} 도착 및 귀가 출발",
                "도착지역": start_area,
                "금액": 0,
                "현장별도": "없음",
                "대안목록": [],
                "default_idx": 0,
                "is_must": False
            }
        ]

        if chosen_accom_dict and len(active_stay_dates) > 0:
            milestone_items.append({
                "row_type": "milestone",
                "date_str": active_stay_dates[0],
                "start_min": ci_min,
                "end_min": ci_min + 15,
                "날짜": DATE_META[active_stay_dates[0]]["label"],
                "시각": f"{min_to_time(ci_min)} ~ {min_to_time(ci_min+15)}",
                "구분": f"🏨 숙소 체크인 ({nights}박)",
                "선택상품": f"{accom_name} 체크인 ({nights}박 예약금 포함)",
                "도착지역": accom_area,
                "금액": accom_cost,  # 최종 일정표 금액 합계에 숙소 예약금 직접 포함
                "현장별도": accom_fee_txt,
                "대안목록": [],
                "default_idx": 0,
                "is_must": False
            })
            milestone_items.append({
                "row_type": "milestone",
                "date_str": active_dates[-1],
                "start_min": 10 * 60 + 40,
                "end_min": 11 * 60,
                "날짜": DATE_META[active_dates[-1]]["label"],
                "시각": "10:40 ~ 11:00",
                "구분": "🧳 숙소 체크아웃",
                "선택상품": f"{accom_name} 체크아웃 ({accom_area})",
                "도착지역": accom_area,
                "금액": 0,
                "현장별도": "없음",
                "대안목록": [],
                "default_idx": 0,
                "is_must": False
            })

        all_events = [x[3] for x in anchored_items] + filled_items + milestone_items
        all_events.sort(key=lambda x: (x["date_str"], x["start_min"]))

        return all_events, excluded_reasons, budget_over_musts

    # ---------------------------------------------------------
    # 버튼 클릭 시 필수 선택 항목 개별 검증
    # ---------------------------------------------------------
    if generate_btn:
        unavail_list = []
        avail_list = []
        for m_name in selected_must:
            m_row = df[df["name"] == m_name].iloc[0]
            possible_in_trip = [d for d in trip_dates if is_available_on_date(m_row, d, pax)[0]]
            if not possible_in_trip:
                reasons_per_day = [f"{DATE_META[d]['label']}: {is_available_on_date(m_row, d, pax)[1]}" for d in trip_dates]
                alt_dates = find_alternative_dates_for_product(m_row, pax)
                unavail_list.append({
                    "name": m_name,
                    "product_id": m_row["product_id"],
                    "reasons": " / ".join(reasons_per_day),
                    "alt_dates": alt_dates
                })
            else:
                avail_list.append(m_name)

        if unavail_list:
            st.session_state.unavailable_musts = unavail_list
            st.session_state.kept_musts = avail_list
            st.session_state.skipped_must_names = []
            st.session_state.budget_over_musts = []
            st.session_state.plan_result = None
        else:
            items, stats, b_over = build_schedule(trip_dates, stay_dates, avail_list)
            st.session_state.plan_result = items
            st.session_state.plan_stats = stats
            st.session_state.selected_accom = chosen_accom_dict
            st.session_state.unavailable_musts = []
            st.session_state.kept_musts = avail_list
            st.session_state.skipped_must_names = []
            st.session_state.budget_over_musts = b_over

    elif st.session_state.override_skip_musts:
        kept = st.session_state.kept_musts
        items, stats, b_over = build_schedule(trip_dates, stay_dates, kept)
        st.session_state.plan_result = items
        st.session_state.plan_stats = stats
        st.session_state.selected_accom = chosen_accom_dict
        st.session_state.unavailable_musts = []
        st.session_state.budget_over_musts = b_over
        st.session_state.override_skip_musts = False

    # ---------------------------------------------------------
    # 필수 선택 항목 부분 불가능 경고창 & 분기 선택 버튼 UI
    # ---------------------------------------------------------
    if st.session_state.unavailable_musts:
        st.divider()
        st.error("🚨 **선택하신 필수 프로그램 중 현재 여행 일정에서 예약할 수 없는 항목이 있습니다.**")
        
        suggested_new_dates = None
        for u in st.session_state.unavailable_musts:
            st.markdown(f"- ❌ **예약 불가 항목:** `{u['name']}` ({u['product_id']})")
            st.markdown(f"  - **불가 사유:** {u['reasons']}")
            if u["alt_dates"]:
                alt_labels = [DATE_META[d]["label"] for d in u["alt_dates"]]
                st.markdown(f"  - **이용 가능 날짜:** {', '.join(alt_labels)}")
                suggested_new_dates = u["alt_dates"]
            else:
                st.markdown("  - **이용 가능 날짜:** 전체 기간(12/17~12/21) 중 잔여 재고가 모두 소진되었습니다.")

        if st.session_state.kept_musts:
            kept_str = ", ".join([f"`{k}`" for k in st.session_state.kept_musts])
            st.info(f"✅ **예약 가능하여 유지되는 필수 항목:** {kept_str}")

        col_opt1, col_opt2 = st.columns(2)
        with col_opt1:
            if suggested_new_dates:
                target_d = suggested_new_dates[0]
                target_idx = ALL_DATES.index(target_d)
                new_s = ALL_DATES[max(0, target_idx - 1)]
                new_e = ALL_DATES[min(len(ALL_DATES) - 1, max(0, target_idx - 1) + 2)]
                if st.button(
                    f"📅 불가 항목이 가능한 일정({DATE_META[new_s]['label']} ~ {DATE_META[new_e]['label']})으로 조정하기",
                    type="primary",
                    use_container_width=True
                ):
                    st.session_state.override_start_date = new_s
                    st.session_state.override_end_date = new_e
                    st.session_state.unavailable_musts = []
                    st.rerun()
            else:
                st.button(
                    "📅 일정 조정 불가 (전체 기간 재고 소진 상품 포함)",
                    disabled=True,
                    use_container_width=True
                )

        with col_opt2:
            unavail_names = [u["name"] for u in st.session_state.unavailable_musts]
            btn_label = (
                f"⏭️ 불가한 {len(unavail_names)}개만 제외하고 나머지 필수 항목 유지하여 진행"
                if st.session_state.kept_musts
                else f"⏭️ 불가한 {len(unavail_names)}개 항목 비포함하고 현재 일정대로 진행"
            )
            if st.button(btn_label, type="primary" if not suggested_new_dates else "secondary", use_container_width=True):
                st.session_state.skipped_must_names = unavail_names
                st.session_state.override_skip_musts = True
                st.rerun()

    # ---------------------------------------------------------
    # Step 4. 최종 여행계획 제공 (예산 반영 + 빈 일정 수동 추가 가능)
    # ---------------------------------------------------------
    if st.session_state.plan_result is not None:
        st.divider()
        st.subheader("Step 4. AI 맞춤형 전 일정 타임라인 & 실시간 수정")

        if st.session_state.skipped_must_names:
            skipped_txt = ", ".join([f"`{n}`" for n in st.session_state.skipped_must_names])
            kept_txt = ", ".join([f"`{n}`" for n in st.session_state.kept_musts]) if st.session_state.kept_musts else "없음"
            st.warning(
                f"ℹ️ **필수 항목 부분 반영 안내:** 예약 불가한 {skipped_txt}만 제외되었으며, "
                f"예약 가능한 필수 항목({kept_txt})은 실제 운영 시간에 맞춰 최우선 고정되었습니다."
            )

        if st.session_state.budget_over_musts:
            b_txt = ", ".join([f"`{n}`" for n in st.session_state.budget_over_musts])
            st.error(f"⚠️ 설정하신 예약 총 예산({total_budget:,}원)을 초과하여 필수 항목 중 {b_txt}은 자동 배정되지 못했습니다. 아래 드롭다운에서 예산을 추가해 직접 선택할 수 있습니다.")

        ex = st.session_state.plan_stats
        st.success(
            f"✅ **예약 병목 사전 차단 및 예산 맞춤 구성 완료:** "
            f"**재고 매진 {ex['재고 부족/매진']}건**, **휴무/미운영 {ex['휴무/미운영']}건**, "
            f"**비선호 키워드 {ex['비선호 태그']}건**을 걸러내고, 설정 예산(**{total_budget:,}원**) 한도 내에서 일정을 채웠습니다. "
            f"예산 부족으로 비워진(`⏸️ 일정 없음`) 시간대도 드롭다운을 눌러 원하는 상품을 직접 추가할 수 있습니다."
        )

        accom_info = st.session_state.selected_accom
        nights = len(stay_dates)
        accom_total = 0
        accom_extra_note = "없음"
        if accom_info and nights > 0:
            accom_total = int(accom_info["price"] * nights)
            accom_extra_note = accom_info["fee_note"] if pd.notna(accom_info["fee_note"]) else "없음"
            st.info(
                f"🏨 **숙소 예약 ({nights}박 - 총 예산 포함):** **{accom_info['name']}** (`{accom_info['area']}` 권역) | "
                f"**숙소 예약금 {accom_total:,}원** *(예산 외 현장결제: {accom_extra_note})*"
            )

        plan_list = st.session_state.plan_result
        st.markdown("#### 🔄 일정별 세부 타임라인 (`도착 → 이동 → 상품 → 이동 → 상품` 순 / 비워진 슬롯에서도 유료 상품 추가 선택 가능)")

        timeline_rows = []
        cat_totals = {"숙소": 0, "투어": 0, "티켓": 0, "맛집": 0}
        total_travel_mins = 0
        extra_notes = []
        if accom_extra_note != "없음":
            extra_notes.append(f"숙소({accom_info['name']}): {accom_extra_note}")

        prev_loc = None
        prev_date_str = None

        for i, item in enumerate(plan_list):
            if item["row_type"] == "milestone":
                parsed_cat = "숙소" if "숙소 체크인" in item["구분"] else "일정"
                parsed_name = item["선택상품"]
                parsed_area = item["도착지역"]
                parsed_cost = item["금액"]
                extra_part = item.get("현장별도", "없음")
            else:
                col_t, col_s, col_sel, col_area, col_cost = st.columns([1.2, 1.4, 3.6, 1.1, 1.0])
                with col_t:
                    st.write(f"**{item['날짜']}**")
                    st.caption(item["시각"])
                with col_s:
                    if item.get("is_must"):
                        st.markdown(f"**{item['구분']}**")
                    else:
                        st.write(item["구분"])
                with col_sel:
                    new_choice = st.selectbox(
                        f"slot_select_{i}",
                        options=item["대안목록"],
                        index=item.get("default_idx", 0),
                        label_visibility="collapsed",
                        key=f"widget_slot_{i}_{item['date_str']}_{item['start_min']}"
                    )
                    parts = [p.strip() for p in new_choice.split("|")]
                    cat_match = re.match(r"\[(.*?)\]\s*(.*)", parts[0])
                    parsed_cat = cat_match.group(1) if cat_match else "투어"
                    parsed_name = cat_match.group(2) if cat_match else parts[0]
                    # "지역 (이동 XX분)" 또는 "지역"에서 지역명만 깔끔하게 추출
                    parsed_area = parts[1].split("(")[0].strip()
                    
                    cost_part = parts[2].split("(")[0].strip()
                    parsed_cost = int(cost_part.replace("원", "").replace(",", ""))
                    extra_part = parts[2].split("현장별도:")[1].rstrip(")").strip() if "현장별도:" in parts[2] else "없음"
                    if extra_part != "없음":
                        extra_notes.append(f"{parsed_name}: {extra_part}")
                with col_area:
                    st.write(f"📍 **{parsed_area}**")
                with col_cost:
                    st.write(f"**{parsed_cost:,}원**")
                    st.caption(f"{parsed_cat}")

            # 2) 직전 일정과 현재 일정 사이에 '이동(🚆 이동)' 행 별도 생성
            # 단, 현재 슬롯이 '일정 없음(빈 일정)'이더라도 지역 이동이 필요하거나 다음 일정을 위해 위치를 유지함
            if prev_loc is not None:
                origin_loc = prev_loc if prev_date_str == item["date_str"] else (accom_info["area"] if accom_info else prev_loc)
                # 빈 일정인 경우 불필요한 장소 이동을 발생시키지 않고 직전 위치에 머무름
                if parsed_cat == "빈 일정":
                    parsed_area = origin_loc
                else:
                    slot_h = item["start_min"] // 60
                    move_mins, transit_note = get_travel_info(origin_loc, parsed_area, slot_h)
                    total_travel_mins += move_mins

                    move_end = item["start_min"]
                    move_start = max(0, move_end - move_mins)
                    move_time_str = f"{min_to_time(move_start)} ~ {min_to_time(move_end)}"

                    st.caption(f"  ↳ 🚆 **이동 ({move_time_str}, {move_mins}분):** `{origin_loc}` → `{parsed_area}` ({transit_note})")

                    timeline_rows.append({
                        "날짜": item["날짜"],
                        "시각": move_time_str,
                        "구분": "🚆 이동",
                        "카테고리": "이동",
                        "일정 / 상품명": f"{origin_loc} → {parsed_area} ({transit_note})",
                        "지역": f"{origin_loc}→{parsed_area}",
                        "소요시간(분)": move_mins,
                        "예약금액(원)": 0,
                        "예산 외 현장결제": "교통비 별도"
                    })

            # 3) 마일스톤(도착/체크인/체크아웃/출발) UI 표시
            if item["row_type"] == "milestone":
                cost_badge = f" — **예약금 {parsed_cost:,}원 포함**" if parsed_cost > 0 else ""
                st.markdown(f"**🚩 {item['날짜']} {item['시각']} | {item['구분']} — {parsed_name}**{cost_badge}")

            # 4) 현재 일정/상품 행을 최종 표에 추가
            if parsed_cat in cat_totals:
                cat_totals[parsed_cat] += parsed_cost

            dur_min = max(15, item["end_min"] - item["start_min"])
            timeline_rows.append({
                "날짜": item["날짜"],
                "시각": item["시각"],
                "구분": item["구분"],
                "카테고리": parsed_cat,
                "일정 / 상품명": parsed_name,
                "지역": parsed_area,
                "소요시간(분)": dur_min,
                "예약금액(원)": parsed_cost,
                "예산 외 현장결제": extra_part
            })

            prev_loc = parsed_area
            prev_date_str = item["date_str"]

        # ---------------------------------------------------------
        # 최종 요약 및 전체 통합 타임라인 표 (표의 금액 합계 == 총 예약 합계)
        # ---------------------------------------------------------
        st.divider()
        st.markdown("#### 💰 최종 예약 예산 정산 (숙소 · 투어 · 티켓 · 식당 예약 합계)")
        
        grand_total = sum(cat_totals.values())
        remain_budget = total_budget - grand_total

        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric(f"🏨 숙소 예약 ({nights}박)", f"{cat_totals['숙소']:,}원")
        m2.metric("🧭 투어 · 🎟️ 티켓 예약", f"{cat_totals['투어'] + cat_totals['티켓']:,}원")
        m3.metric("🍽️ 식당(맛집) 예약", f"{cat_totals['맛집']:,}원")
        m4.metric(
            "✅ 총 예약 합계 (설정 예산 대비)",
            f"{grand_total:,}원",
            delta=f"{remain_budget:,}원 여유" if remain_budget >= 0 else f"{abs(remain_budget):,}원 예산 초과",
            delta_color="normal" if remain_budget >= 0 else "inverse"
        )
        m5.metric("🚆 총 이동시간 (예산 외)", f"{total_travel_mins}분 (약 {total_travel_mins/60:.1f}시간)")

        if remain_budget < 0:
            st.warning(f"💸 **예산 초과 안내:** 직접 추가하신 일정으로 인해 설정 예산({total_budget:,}원)보다 **{abs(remain_budget):,}원**이 더 필요합니다.")

        unique_extras = list(dict.fromkeys(extra_notes))
        extra_display = " / ".join(unique_extras) if unique_extras else "없음"
        st.caption(f"📌 **예산 외 별도 지불 항목 (교통비 및 현장 부대비용):** 대중교통·택시 실비 및 `{extra_display}`")

        st.markdown("#### 📋 최종 통합 일정표 (도착 → 이동 → 상품 → 숙소체크인 → 이동 → 상품 순 / 금액 합계 일치)")
        final_df = pd.DataFrame(timeline_rows)
        st.dataframe(final_df, use_container_width=True, hide_index=True)

        b1, b2 = st.columns([2, 1])
        with b1:
            if st.button("📲 이 일정 그대로 일괄 예약 대행 & 카카오 알림톡 받기 (수수료 5% 안내)", type="primary", use_container_width=True):
                fee = int(grand_total * 0.05)
                st.balloons()
                st.success(
                    f"🎉 **숙소·투어·티켓·식당 일괄 예약 대행 접수가 완료되었습니다!**\n"
                    f"- 총 예약 상품 금액: **{grand_total:,}원** (컨시어지 대행 수수료 5% 별도: **{fee:,}원**)\n"
                    f"- 카카오톡으로 **이동 시간표, 권역별 트램/버스 탑승 안내, 체크인 바코드**가 발송됩니다."
                )
        with b2:
            csv_export = final_df.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                "📥 최종 일정표 CSV 다운로드",
                data=csv_export,
                file_name="haeon_ai_trip_plan.csv",
                mime="text/csv",
                use_container_width=True
            )

with tab_area:
    st.subheader("🗺️ 해온시 5개 권역 간 대중교통 이동 시간 (단위: 분)")
    matrix_df = pd.DataFrame(
        [
            ["구시가", "-", 15, 25, 40, 90],
            ["항구", 15, "-", 20, 35, 80],
            ["신도심", 25, 20, "-", 25, 70],
            ["스타디움지구", 40, 35, 25, "-", 100],
            ["온천마을", 90, 80, 70, 100, "-"],
        ],
        columns=["출발 \\ 도착", "구시가", "항구", "신도심", "스타디움지구", "온천마을"]
    )
    st.table(matrix_df)
    st.markdown("""
    - **해온공항 ↔ 신도심:** 공항철도 30분 (05:30~24:00, 10분 간격)
    - **시내 트램(구시가·항구·신도심·스타디움지구):** 06:00~24:00 운행
    - **온천마을 버스:** 신도심 출발 첫차 07:30, **온천마을 출발 막차 19:00** (1시간 간격)
    - **택시:** 시내 이동 1만~2만원, 온천마을 ↔ 시내 약 9만원 *(예약 예산 외 별도 정산)*
    """)

with tab_explore:
    st.subheader("📊 12월 17일 ~ 21일 해온시 상품 데이터 및 재고 현황")
    st.dataframe(df.drop(columns=["tag_list"]), use_container_width=True)

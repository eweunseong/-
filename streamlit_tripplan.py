import streamlit as st
import pandas as pd
import re

# ---------------------------------------------------------
# 0. 페이지 설정 및 세션 상태 안전 초기화 (AttributeError 원천 차단)
# ---------------------------------------------------------
st.set_page_config(page_title="해온시 AI 맞춤 여행 플래너", page_icon="🧭", layout="wide")

if "is_preset" not in st.session_state:
    st.session_state.is_preset = False
if "plan_result" not in st.session_state:
    st.session_state.plan_result = None
if "plan_stats" not in st.session_state:
    st.session_state.plan_stats = {"재고 부족/매진": 0, "휴무/미운영": 0, "비선호 태그": 0, "예산 초과": 0}
if "selected_accom" not in st.session_state:
    st.session_state.selected_accom = None
if "unavailable_musts" not in st.session_state:
    st.session_state.unavailable_musts = []
if "override_skip_musts" not in st.session_state:
    st.session_state.override_skip_musts = False
if "override_start_date" not in st.session_state:
    st.session_state.override_start_date = None
if "override_end_date" not in st.session_state:
    st.session_state.override_end_date = None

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
            note = "⚠️ 온천버스 막차(19:00) 종료 → 택시(약 9만원, 예산 외) 필요"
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
    """해당 상품이 예약 가능한 다른 날짜 목록 반환"""
    ok_dates = []
    for d in ALL_DATES:
        ok, _ = is_available_on_date(row, d, pax)
        if ok:
            ok_dates.append(d)
    return ok_dates

# ---------------------------------------------------------
# 사이드바
# ---------------------------------------------------------
with st.sidebar:
    st.header("🏢 B2B/B2C 솔루션 개요")
    st.info(
        "**예산 및 동선 설계 원칙:**\n"
        "- **예산 범위:** 숙소, 투어, 티켓, 식당 예약 금액만 포함\n"
        "- **필수 항목 예외 처리:** 매진/휴무 시 일정 조정 또는 비포함 선택 지원\n"
        "- **교통 연계:** 5개 권역 이동시간 및 온천버스 막차(19:00) 반영"
    )
    if st.button("📌 예시 시나리오 자동 입력 (성인 남성 2명)", use_container_width=True):
        st.session_state.is_preset = True
        st.session_state.plan_result = None
        st.session_state.unavailable_musts = []
        st.session_state.override_skip_musts = False
        st.session_state.override_start_date = None
        st.session_state.override_end_date = None
        st.rerun()

preset = st.session_state.is_preset

# ---------------------------------------------------------
# 메인 UI
# ---------------------------------------------------------
st.title("🧭 해온시 AI 맞춤형 여행 플래너")
st.caption("플랫폼 예약 상품(**숙소·투어·티켓·식당**) 예산을 기준으로 지금 바로 예약 가능한 동선을 설계합니다.")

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
        start_point = st.selectbox("첫날 출발 지점", ["해온공항 (공항철도 이용)", "신도심 (역/터미널)"], index=0)
    with c2:
        end_options = [d for d in ALL_DATES if d >= start_date]
        end_default = end_options.index(st.session_state.override_end_date) if st.session_state.override_end_date in end_options else len(end_options) - 1
        end_date = st.selectbox("종료일", end_options, index=end_default)
        pax = st.number_input("여행 인원 (명)", min_value=1, max_value=6, value=2)
    with c3:
        total_budget = st.number_input(
            "예약 총 예산 한도 (원)",
            min_value=100000, max_value=3000000, value=600000, step=50000,
            help="숙소, 투어, 티켓, 식당 예약 금액만 포함됩니다."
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
    st.caption(f"💡 선택 일정: **{DATE_META[start_date]['label']} ~ {DATE_META[end_date]['label']}** ({len(stay_dates)}박 {len(trip_dates)}일) | 예산에는 **숙소·투어·티켓·식당 예약금**만 포함됩니다.")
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
        default_must = ["해온FC vs 항도유나이티드 홈경기 일반석"] if preset else []
        selected_must = st.multiselect(
            "⭐ 필수 포함 프로그램 (시간 고정 우선 배치)",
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

    generate_btn = st.button("🚀 예약 가능한 AI 맞춤 일정 생성하기", type="primary", use_container_width=True)

    # ---------------------------------------------------------
    # 일정 생성 함수 정의
    # ---------------------------------------------------------
    def build_schedule(active_dates, active_stay_dates, active_must_list):
        excluded_reasons = {"재고 부족/매진": 0, "휴무/미운영": 0, "비선호 태그": 0, "예산 초과": 0}
        
        candidates = df[df["category"].isin(["투어", "티켓", "맛집"])].copy()
        avoid_mask = candidates["tag_list"].apply(lambda tags: any(t in avoid_tags for t in tags))
        excluded_reasons["비선호 태그"] = int(avoid_mask.sum())
        candidates = candidates[~avoid_mask].copy()

        def calc_base_score(row):
            score = float(row["rating"]) * 10.0
            for t in row["tag_list"]:
                if t in pref_tags:
                    score += 30.0
            if row["name"] in active_must_list:
                score += 250.0
            return score

        candidates["base_score"] = candidates.apply(calc_base_score, axis=1)

        if "최소화" in travel_pref:
            dist_weight = 1.5
        elif "균형" in travel_pref:
            dist_weight = 0.6
        else:
            dist_weight = 0.1

        nights = len(active_stay_dates)
        accom_cost = int(chosen_accom_dict["price"] * nights) if (chosen_accom_dict and nights > 0) else 0

        # 날짜별 동적 타임슬롯 구성
        slots = []
        for idx_d, d_str in enumerate(active_dates):
            if idx_d == 0:
                slots.extend([
                    (d_str, "12:00", "13:30", "1일차 점심", ["맛집"]),
                    (d_str, "14:00", "16:30", "1일차 오후 액티비티", ["투어", "티켓"]),
                    (d_str, "17:30", "19:00", "1일차 저녁", ["맛집"]),
                    (d_str, "19:30", "21:30", "1일차 야간 체험", ["투어", "티켓", "맛집"]),
                ])
            elif idx_d == len(active_dates) - 1:
                slots.extend([
                    (d_str, "11:00", "12:30", f"{idx_d+1}일차 체크아웃 후 점심", ["맛집"]),
                    (d_str, "13:00", "14:30", f"{idx_d+1}일차 마무리 투어/티켓", ["투어", "티켓"]),
                ])
            else:
                slots.extend([
                    (d_str, "10:00", "12:30", f"{idx_d+1}일차 오전 액티비티", ["투어", "티켓"]),
                    (d_str, "13:00", "14:30", f"{idx_d+1}일차 점심", ["맛집"]),
                    (d_str, "15:00", "17:00", f"{idx_d+1}일차 오후 체험", ["투어", "티켓"]),
                    (d_str, "18:00", "20:00", f"{idx_d+1}일차 메인 이벤트", ["티켓", "투어"]),
                    (d_str, "20:30", "22:30", f"{idx_d+1}일차 뒤풀이/야식", ["맛집"]),
                ])

        plan_items = []
        used_ids = set()
        prev_area = "해온공항" if "해온공항" in start_point else "신도심"
        running_cost = accom_cost

        for date_str, s_time, e_time, slot_name, allowed_cats in slots:
            slot_h = int(s_time.split(":")[0])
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
                    if s_time == "18:00" and 18 in starts:
                        time_bonus = 180
                    elif any(abs(sh - slot_h) <= 1 for sh in starts):
                        time_bonus = 50
                    else:
                        continue

                move_min, transit_note = get_travel_info(prev_area, r["area"], slot_h)
                bus_penalty = -120 if ("막차" in transit_note) else 0
                dup_penalty = -500 if pid in used_ids else 0

                total_sc = r["base_score"] + time_bonus - (move_min * dist_weight) + bus_penalty + dup_penalty
                valid_pool.append((total_sc, move_min, transit_note, r.to_dict()))

            valid_pool.sort(key=lambda x: x[0], reverse=True)

            if valid_pool:
                best_sc, move_min, transit_note, best_row = valid_pool[0]
                item_cost = int(best_row["price"] * pax)

                if running_cost + item_cost <= total_budget:
                    used_ids.add(best_row["product_id"])
                    running_cost += item_cost
                    origin_area = prev_area
                    prev_area = best_row["area"]

                    alt_options = []
                    for _, m_min, t_note, alt_r in valid_pool[:6]:
                        alt_cost = int(alt_r["price"] * pax)
                        alt_fee = alt_r["fee_note"] if pd.notna(alt_r["fee_note"]) else "없음"
                        alt_options.append(
                            f"[{alt_r['category']}] {alt_r['name']} | {alt_r['area']} (이동 {m_min}분) | {alt_cost:,}원 (현장별도: {alt_fee})"
                        )

                    plan_items.append({
                        "날짜": DATE_META[date_str]["label"],
                        "시각": f"{s_time} ~ {e_time}",
                        "구분": slot_name,
                        "선택상품": alt_options[0],
                        "출발지역": origin_area,
                        "도착지역": best_row["area"],
                        "이동시간": move_min,
                        "교통수단": transit_note,
                        "금액": item_cost,
                        "대안목록": alt_options,
                    })
                else:
                    excluded_reasons["예산 초과"] += 1

        return plan_items, excluded_reasons

    # ---------------------------------------------------------
    # 버튼 클릭 시 필수 선택 항목 사전 검증 및 실행
    # ---------------------------------------------------------
    if generate_btn or st.session_state.override_skip_musts:
        unavail_list = []
        if not st.session_state.override_skip_musts:
            for m_name in selected_must:
                m_row = df[df["name"] == m_name].iloc[0]
                # 선택한 여행 날짜 중 하루라도 예약 가능한지 확인
                possible_in_trip = [d for d in trip_dates if is_available_on_date(m_row, d, pax)[0]]
                if not possible_in_trip:
                    # 불가 사유 수집 및 전체 기간(12/17~21) 중 가능한 대체 날짜 탐색
                    reasons_per_day = [f"{DATE_META[d]['label']}: {is_available_on_date(m_row, d, pax)[1]}" for d in trip_dates]
                    alt_dates = find_alternative_dates_for_product(m_row, pax)
                    unavail_list.append({
                        "name": m_name,
                        "product_id": m_row["product_id"],
                        "reasons": " / ".join(reasons_per_day),
                        "alt_dates": alt_dates
                    })

        if unavail_list and not st.session_state.override_skip_musts:
            # 필수 선택 항목이 불가능할 때 경고 및 사용자 선택 대기
            st.session_state.unavailable_musts = unavail_list
            st.session_state.plan_result = None
        else:
            # 정상 실행 또는 '비포함하고 진행' 선택 시
            valid_musts = [m for m in selected_must if m not in [u["name"] for u in st.session_state.unavailable_musts]]
            items, stats = build_schedule(trip_dates, stay_dates, valid_musts)
            st.session_state.plan_result = items
            st.session_state.plan_stats = stats
            st.session_state.selected_accom = chosen_accom_dict
            st.session_state.unavailable_musts = []
            st.session_state.override_skip_musts = False

    # ---------------------------------------------------------
    # 필수 선택 항목 불가능 경고창 & 분기 선택 버튼 UI
    # ---------------------------------------------------------
    if st.session_state.unavailable_musts:
        st.divider()
        st.error("🚨 **필수 선택 프로그램 중 현재 여행 일정에서 예약할 수 없는 항목이 있습니다.**")
        
        suggested_new_dates = None
        for u in st.session_state.unavailable_musts:
            st.markdown(f"- **불가 상품:** `{u['name']}` ({u['product_id']})")
            st.markdown(f"  - **불가 사유:** {u['reasons']}")
            if u["alt_dates"]:
                alt_labels = [DATE_META[d]["label"] for d in u["alt_dates"]]
                st.markdown(f"  - **이용 가능 날짜:** {', '.join(alt_labels)}")
                suggested_new_dates = u["alt_dates"]
            else:
                st.markdown("  - **이용 가능 날짜:** 전체 기간(12/17~12/21) 중 잔여 재고가 모두 소진되었습니다.")

        col_opt1, col_opt2 = st.columns(2)
        with col_opt1:
            if suggested_new_dates:
                target_d = suggested_new_dates[0]
                target_idx = ALL_DATES.index(target_d)
                new_s = ALL_DATES[max(0, target_idx - 1)]
                new_e = ALL_DATES[min(len(ALL_DATES) - 1, max(0, target_idx - 1) + 2)]
                if st.button(
                    f"📅 이용 가능한 일정({DATE_META[new_s]['label']} ~ {DATE_META[new_e]['label']})으로 자동 조정하기",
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
            if st.button(
                "⏭️ 해당 항목 비포함(제외)하고 현재 일정대로 진행하기",
                use_container_width=True
            ):
                st.session_state.override_skip_musts = True
                st.rerun()

    # ---------------------------------------------------------
    # Step 4. 최종 여행계획 제공 & 실시간 수정 UI
    # ---------------------------------------------------------
    if st.session_state.plan_result is not None:
        st.divider()
        st.subheader("Step 4. AI 맞춤형 여행 계획표 & 실시간 수정")

        ex = st.session_state.plan_stats
        st.success(
            f"✅ **예약 병목 사전 차단 완료:** 전체 55개 상품 중 "
            f"**재고 매진 {ex['재고 부족/매진']}건**, **휴무/미운영 {ex['휴무/미운영']}건**, "
            f"**비선호 키워드 {ex['비선호 태그']}건**, **예약 예산 초과 {ex['예산 초과']}건**을 걸러내고 "
            f"선택하신 동선 기준(**{travel_pref.split('(')[0].strip()}**)에 맞춰 일정을 구성했습니다."
        )

        accom_info = st.session_state.selected_accom
        nights = len(stay_dates)
        accom_total = 0
        accom_extra_note = "없음"
        if accom_info and nights > 0:
            accom_total = int(accom_info["price"] * nights)
            accom_extra_note = accom_info["fee_note"] if pd.notna(accom_info["fee_note"]) else "없음"
            st.info(
                f"🏨 **숙소 예약 ({nights}박 - 예산 포함):** **{accom_info['name']}** (`{accom_info['area']}` 권역) | "
                f"**숙소 예약금 {accom_total:,}원** *(예산 외 현장결제: {accom_extra_note})*"
            )

        plan_list = st.session_state.plan_result
        st.markdown("#### 🔄 일정별 세부 계획 (드롭다운 변경 시 예약 예산과 이동시간이 즉시 재계산됩니다)")

        updated_rows = []
        cat_totals = {"투어": 0, "티켓": 0, "맛집": 0}
        total_travel_mins = 0
        extra_notes = []
        if accom_extra_note != "없음":
            extra_notes.append(f"숙소({accom_info['name']}): {accom_extra_note}")

        prev_loc = "해온공항" if "해온공항" in start_point else "신도심"

        for i, item in enumerate(plan_list):
            col_t, col_s, col_sel, col_move, col_cost = st.columns([1.3, 1.4, 3.4, 1.4, 1.0])
            with col_t:
                st.write(f"**{item['날짜']}**")
                st.caption(item["시각"])
            with col_s:
                st.write(item["구분"])
            with col_sel:
                new_choice = st.selectbox(
                    f"slot_select_{i}",
                    options=item["대안목록"],
                    index=0,
                    label_visibility="collapsed",
                    key=f"widget_slot_{i}"
                )
                parts = [p.strip() for p in new_choice.split("|")]
                cat_match = re.match(r"\[(.*?)\]\s*(.*)", parts[0])
                parsed_cat = cat_match.group(1) if cat_match else "투어"
                parsed_name = cat_match.group(2) if cat_match else parts[0]
                parsed_area = parts[1].split("(")[0].strip()
                
                cost_part = parts[2].split("(")[0].strip()
                parsed_cost = int(cost_part.replace("원", "").replace(",", ""))
                
                extra_part = parts[2].split("현장별도:")[1].rstrip(")").strip() if "현장별도:" in parts[2] else "없음"
                if extra_part != "없음":
                    extra_notes.append(f"{parsed_name}: {extra_part}")

                slot_h = int(item["시각"].split(":")[0])
                recalc_mins, recalc_note = get_travel_info(prev_loc, parsed_area, slot_h)

            with col_move:
                st.write(f"📍 **{parsed_area}**")
                st.caption(f"{prev_loc}→{parsed_area} **{recalc_mins}분** ({recalc_note})")
            with col_cost:
                st.write(f"**{parsed_cost:,}원**")
                st.caption(f"{parsed_cat} 예약")

            if parsed_cat in cat_totals:
                cat_totals[parsed_cat] += parsed_cost
            total_travel_mins += recalc_mins

            updated_rows.append({
                "날짜": item["날짜"],
                "시각": item["시각"],
                "일정 구분": item["구분"],
                "카테고리": parsed_cat,
                "상품명": parsed_name,
                "지역": parsed_area,
                "이동 경로": f"{prev_loc} → {parsed_area}",
                "이동시간(분)": recalc_mins,
                "교통편": recalc_note,
                "예약금액(원)": parsed_cost,
                "예산 외 현장결제": extra_part
            })
            prev_loc = parsed_area

        st.divider()
        st.markdown("#### 💰 예약 예산 정산 (숙소 · 투어 · 티켓 · 식당 예약 합계)")
        
        activity_total = sum(cat_totals.values())
        grand_total = accom_total + activity_total
        remain_budget = total_budget - grand_total

        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric(f"🏨 숙소 예약 ({nights}박)", f"{accom_total:,}원")
        m2.metric("🧭 투어 · 🎟️ 티켓 예약", f"{cat_totals['투어'] + cat_totals['티켓']:,}원")
        m3.metric("🍽️ 식당(맛집) 예약", f"{cat_totals['맛집']:,}원")
        m4.metric("✅ 총 예약 합계 (잔여 예산)", f"{grand_total:,}원", delta=f"{remain_budget:,}원 여유")
        m5.metric("🚆 총 이동시간 (예산 외)", f"{total_travel_mins}분 (약 {total_travel_mins/60:.1f}시간)")

        unique_extras = list(dict.fromkeys(extra_notes))
        extra_display = " / ".join(unique_extras) if unique_extras else "없음"
        st.caption(f"📌 **예산 외 별도 지불 항목 (교통비 및 현장 부대비용):** 대중교통·택시 실비 및 `{extra_display}`")

        st.dataframe(pd.DataFrame(updated_rows), use_container_width=True, hide_index=True)

        b1, b2 = st.columns([2, 1])
        with b1:
            if st.button("📲 이 일정 그대로 일괄 예약 대행 & 카카오 알림톡 받기 (수수료 5% 안내)", type="primary", use_container_width=True):
                fee = int(grand_total * 0.05)
                st.balloons()
                st.success(
                    f"🎉 **숙소·투어·티켓·식당 일괄 예약 대행 접수가 완료되었습니다!**\n"
                    f"- 총 예약 상품 금액: **{grand_total:,}원** (컨시어지 대행 수수료 5% 별도: **{fee:,}원**)\n"
                    f"- 카카오톡으로 **권역별 트램/버스 탑승 안내, 체크인 바코드, 1시간 전 리마인더**가 발송됩니다."
                )
        with b2:
            csv_export = pd.DataFrame(updated_rows).to_csv(index=False).encode("utf-8-sig")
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

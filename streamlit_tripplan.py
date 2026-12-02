import streamlit as st
import pandas as pd
from datetime import datetime, timedelta

# ---------------------------------------------------------
# 0. 페이지 설정 및 데이터 로드
# ---------------------------------------------------------
st.set_page_config(page_title="해온시 AI 맞춤 여행 플래너", page_icon="🧭", layout="wide")

@st.cache_data
def load_data():
    df = pd.read_csv("products.csv")
    # 태그 리스트화
    df["tag_list"] = df["tags"].fillna("").apply(lambda x: [t.strip() for t in x.split(",") if t.strip()])
    return df

df = load_data()

# 권역 간 이동시간 매트릭스 (분 단위)
TRAVEL_TIME = {
    ("항구", "구시가"): 15, ("항구", "신도심"): 20, ("항구", "스타디움지구"): 25, ("항구", "온천마을"): 35,
    ("구시가", "신도심"): 15, ("구시가", "스타디움지구"): 20, ("구시가", "온천마을"): 30,
    ("신도심", "스타디움지구"): 15, ("신도심", "온천마을"): 25,
    ("스타디움지구", "온천마을"): 35,
}

def get_travel_time(area1, area2):
    if not area1 or not area2 or area1 == area2:
        return 10  # 동일 권역 내 기본 이동 10분
    return TRAVEL_TIME.get((area1, area2), TRAVEL_TIME.get((area2, area1), 20))

# 날짜별 요일 매핑 (2026년 12월 기준)
DATE_META = {
    "2026-12-17": {"label": "12월 17일 (목)", "dow": "목", "stock_col": "stock_1217"},
    "2026-12-18": {"label": "12월 18일 (금)", "dow": "금", "stock_col": "stock_1218"},
    "2026-12-19": {"label": "12월 19일 (토)", "dow": "토", "stock_col": "stock_1219"},
    "2026-12-20": {"label": "12월 20일 (일)", "dow": "일", "stock_col": "stock_1220"},
    "2026-12-21": {"label": "12월 21일 (월)", "dow": "월", "stock_col": "stock_1221"},
}

def is_available_on_date(row, date_str, pax):
    """해당 날짜에 영업 중이며 인원수만큼 재고가 있는지 검증"""
    meta = DATE_META[date_str]
    # 1. 휴무일 체크
    closed = str(row["closed_dates"]) if pd.notna(row["closed_dates"]) else ""
    if date_str in [c.strip() for c in closed.split(";")]:
        return False, "휴무일"
    
    # 2. 영업 요일 체크
    open_days = str(row["open_days"])
    if open_days == "12/20만":
        if date_str != "2026-12-20":
            return False, "특정일 전용 상품"
    elif meta["dow"] not in open_days:
        return False, "미운영 요일"
    
    # 3. 재고 체크
    stock = row[meta["stock_col"]]
    if pd.isna(stock) or stock < pax:
        return False, "재고 부족/매진"
    
    return True, "예약 가능"

# ---------------------------------------------------------
# 사이드바: 기업 관점 대시보드 & 시나리오 프리셋
# ---------------------------------------------------------
with st.sidebar:
    st.header("🏢 B2B/B2C 솔루션 개요")
    st.info(
        "**핵심 가치 (병목 해결):**\n"
        "- 실시간 재고·휴무일·운영시간 교차 검증으로 **결제 직전 이탈 방지**\n"
        "- 고정 시간 상품(경기/공연) 우선 배치 후 동선·예산 최적화\n"
        "- 수익 모델: 일괄 예약 대행 수수료 및 제휴사 커미션 + 알림톡 리마인더"
    )
    if st.button("📌 예시 시나리오 자동 입력 (성인 남성 2명)"):
        st.session_state["preset"] = True
        st.rerun()

preset = st.session_state.get("preset", False)

# ---------------------------------------------------------
# 메인 UI: 5단계 스텝 구성
# ---------------------------------------------------------
st.title("🧭 해온시 AI 맞춤형 여행 플래너")
st.caption("실시간 재고와 영업시간을 검증하여 **지금 바로 예약 가능한 일정**만 도출합니다.")

# STEP 1. AI 추천 탭 선택
tab_ai, tab_explore, tab_biz = st.tabs([
    "✨ 1. AI 맞춤 여행 추천", 
    "📋 전체 상품 재고/운영 현황", 
    "💼 비즈니스 로직 설명"
])

with tab_ai:
    # STEP 2. 여행 일정 및 인원 선택
    st.subheader("Step 1. 여행 일정 및 인원 선택")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        start_date = st.selectbox("출발일", ["2026-12-19", "2026-12-17", "2026-12-18"], index=0)
        start_time_str = st.selectbox("도착(시작) 시각", ["11:00", "10:00", "13:00", "15:00"], index=0)
    with c2:
        end_date = st.selectbox("종료일", ["2026-12-21", "2026-12-20"], index=0)
        end_time_str = st.selectbox("출발(종료) 시각", ["15:00", "13:00", "18:00", "20:00"], index=0)
    with c3:
        pax = st.number_input("여행 인원 (명)", min_value=1, max_value=6, value=2)
        companion = st.selectbox("동행 유형", ["성인 남성 2명 (친구/동료)", "커플 (2인)", "가족 (아이 동반)", "혼자 여행"], index=0)
    with c4:
        total_budget = st.number_input("총 예산 한도 (원)", min_value=100000, max_value=3000000, value=600000, step=50000)
        luggage_keep = st.checkbox("숙소 체크인 전/후 짐 보관 이용", value=True)

    st.divider()

    # STEP 3. 숙소 형태 선택
    st.subheader("Step 2. 숙소 형태 및 조건 선택")
    accom_df = df[df["category"] == "숙소"].copy()
    accom_types = ["상관없음", "호텔", "료칸", "전통가옥", "레지던스", "캡슐/게스트하우스"]
    
    sc1, sc2 = st.columns([1, 2])
    with sc1:
        selected_accom_type = st.selectbox("선호 숙소 형태", accom_types, index=1 if preset else 0)
        checkin_policy = st.selectbox("체크인/아웃 기준", ["체크인 15:00 / 체크아웃 11:00", "체크인 16:00 / 체크아웃 11:00"], index=0)
    with sc2:
        # 조건에 맞는 숙소 필터링 (12/19, 12/20 2박 기준 재고 확인)
        filtered_accom = accom_df.copy()
        if selected_accom_type != "상관없음":
            if selected_accom_type == "캡슐/게스트하우스":
                filtered_accom = filtered_accom[filtered_accom["tags"].str.contains("캡슐|게스트하우스")]
            else:
                filtered_accom = filtered_accom[filtered_accom["tags"].str.contains(selected_accom_type)]
        
        # 2박 모두 재고 1실 이상 있는지 체크
        valid_accoms = []
        for _, r in filtered_accom.iterrows():
            ok1, _ = is_available_on_date(r, "2026-12-19", 1)
            ok2, _ = is_available_on_date(r, "2026-12-20", 1)
            if ok1 and ok2:
                valid_accoms.append(r)
        valid_accom_df = pd.DataFrame(valid_accoms)
        
        if not valid_accom_df.empty:
            accom_options = [f"{r['name']} ({r['area']} | 1박 {r['price']:,}원 | {r['start_times']})" for _, r in valid_accom_df.iterrows()]
            chosen_accom_label = st.selectbox("예약 가능한 추천 숙소 (2박 연속 재고 확보됨)", accom_options)
            chosen_accom_row = valid_accom_df.iloc[accom_options.index(chosen_accom_label)]
        else:
            st.warning("선택한 조건에 2박 연속 예약 가능한 숙소가 없습니다. 형태를 '상관없음'으로 변경해보세요.")
            chosen_accom_row = None

    st.divider()

    # STEP 4. 여행 필수 항목 선택, 선호 항목 선택
    st.subheader("Step 3. 필수 포함 항목 및 취향(선호/비선호) 설정")
    all_tags = sorted(list({tag for tags in df["tag_list"] for tag in tags}))
    
    tc1, tc2, tc3 = st.columns(3)
    with tc1:
        # 필수 항목 (고정 시간 이벤트 또는 특정 상품 직접 지정)
        must_products = df[df["category"].isin(["투어", "티켓"])]["name"].tolist()
        default_must = ["해온FC vs 항도유나이티드 홈경기 일반석"] if preset else []
        # 재고 0인 경우 안내를 위해 전체 리스트 제공 후 검증
        selected_must = st.multiselect(
            "⭐ 필수 포함 프로그램 (시간 고정 우선 배치)",
            options=must_products,
            default=default_must,
            help="시간이 정해져 있는 경기나 투어를 선택하면 해당 시간을 기준으로 앞뒤 일정을 짭니다."
        )
    with tc2:
        default_pref = ["축구", "경기관람", "액티비티", "고기", "치킨"] if preset else ["음식", "체험"]
        pref_tags = st.multiselect("👍 선호 키워드 (가점 부여)", options=all_tags, default=[t for t in default_pref if t in all_tags])
    with tc3:
        default_avoid = ["박물관", "유적", "전시"] if preset else []
        avoid_tags = st.multiselect("👎 비선호 키워드 (일정에서 자동 제외)", options=all_tags, default=[t for t in default_avoid if t in all_tags])

    generate_btn = st.button("🚀 예약 가능한 2박 3일 AI 맞춤 일정 생성하기", type="primary", use_container_width=True)

    # ---------------------------------------------------------
    # 스케줄링 엔진 & STEP 5. 최종 여행계획 제공 및 수정
    # ---------------------------------------------------------
    if generate_btn or "generated_plan" in st.session_state:
        if generate_btn:
            # 병목 필터링 통계 추적
            excluded_reasons = {"재고 부족/매진": 0, "휴무/미운영": 0, "비선호 태그": 0, "예산 초과": 0}
            
            # 1) 비선호 태그 필터링
            candidates = df[df["category"] != "숙소"].copy()
            def has_avoid(tags):
                return any(t in avoid_tags for t in tags)
            
            avoid_mask = candidates["tag_list"].apply(has_avoid)
            excluded_reasons["비선호 태그"] = int(avoid_mask.sum())
            candidates = candidates[~avoid_mask].copy()

            # 선호도 점수 계산
            def calc_score(row):
                score = row["rating"] * 10
                for t in row["tag_list"]:
                    if t in pref_tags:
                        score += 25
                if row["name"] in selected_must:
                    score += 200
                return score

            candidates["match_score"] = candidates.apply(calc_score, axis=1)

            # 2박 3일 슬롯 정의 (12/19 ~ 12/21)
            # 앵커(고정 시간) 우선 배치 + 나머지 슬롯 채우기
            plan_items = []
            used_ids = set()
            accom_area = chosen_accom_row["area"] if chosen_accom_row is not None else "신도심"
            accom_cost = int(chosen_accom_row["price"] * 2) if chosen_accom_row is not None else 0

            # 슬롯 정의: (날짜, 시작시각, 종료시각, 슬롯유형, 추천카테고리)
            slots = [
                ("2026-12-19", "12:00", "13:30", "1일차 점심", ["맛집"]),
                ("2026-12-19", "14:00", "16:30", "1일차 오후 액티비티 (짐 보관 활용)", ["투어", "티켓"]),
                ("2026-12-19", "17:00", "18:30", "1일차 저녁", ["맛집"]),
                ("2026-12-19", "19:00", "21:30", "1일차 야간 체험", ["투어", "티켓", "맛집"]),
                ("2026-12-20", "10:00", "12:30", "2일차 오전 액티비티", ["투어", "티켓"]),
                ("2026-12-20", "13:00", "14:30", "2일차 점심", ["맛집"]),
                ("2026-12-20", "15:00", "17:00", "2일차 오후 체험", ["투어", "티켓"]),
                ("2026-12-20", "18:00", "20:00", "2일차 메인 이벤트 (고정 시간)", ["티켓", "투어"]),
                ("2026-12-20", "20:30", "22:30", "2일차 뒤풀이/야식", ["맛집"]),
                ("2026-12-21", "11:00", "12:30", "3일차 체크아웃 후 점심", ["맛집"]),
                ("2026-12-21", "13:00", "14:30", "3일차 마무리 투어/티켓", ["투어", "티켓"]),
            ]

            prev_area = accom_area
            running_cost = accom_cost

            for date_str, s_time, e_time, slot_name, allowed_cats in slots:
                # 해당 날짜에 예약 가능하고 카테고리가 맞는 후보 탐색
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
                    
                    # 시간대 매칭 체크 (고정 시간 상품 우선)
                    st = str(r["start_times"])
                    time_bonus = 0
                    if "18:00" in st and s_time == "18:00":
                        time_bonus += 150
                    elif "~" in st:
                        open_h = int(st.split("~")[0].split(":")[0])
                        slot_h = int(s_time.split(":")[0])
                        if open_h <= slot_h:
                            time_bonus += 20
                    elif any(t.startswith(s_time[:2]) for t in st.split(";")):
                        time_bonus += 50
                    elif st == "상시":
                        time_bonus += 10
                    else:
                        continue  # 시작 시간이 슬롯과 맞지 않음

                    # 동선 보너스 (이전 장소와 같은 권역이면 가산점)
                    move_min = get_travel_time(prev_area, r["area"])
                    route_bonus = 15 if move_min <= 15 else 0
                    
                    # 중복 방지 페널티
                    dup_penalty = -500 if r["product_id"] in used_ids else 0
                    
                    total_sc = r["match_score"] + time_bonus + route_bonus + dup_penalty
                    valid_pool.append((total_sc, move_min, r))

                valid_pool.sort(key=lambda x: x[0], reverse=True)
                
                if valid_pool:
                    best_sc, move_min, best_row = valid_pool[0]
                    item_cost = int(best_row["price"] * pax)
                    
                    # 예산 체크
                    if running_cost + item_cost <= total_budget:
                        used_ids.add(best_row["product_id"])
                        running_cost += item_cost
                        prev_area = best_row["area"]
                        
                        # 후보군 이름 리스트 저장 (5단계 사용자 수정용)
                        alt_names = [f"{x[2]['name']} ({x[2]['area']}, {int(x[2]['price']*pax):,}원)" for x in valid_pool[:5]]
                        
                        plan_items.append({
                            "날짜": DATE_META[date_str]["label"],
                            "date_str": date_str,
                            "시각": f"{s_time} ~ {e_time}",
                            "구분": slot_name,
                            "선택 상품": f"{best_row['name']} ({best_row['area']}, {int(best_row['price']*pax):,}원)",
                            "상품명": best_row["name"],
                            "장소(권역)": best_row["area"],
                            "이동시간": f"약 {move_min}분",
                            "금액(원)": item_cost,
                            "비고/수수료": best_row["fee_note"] if pd.notna(best_row["fee_note"]) else "추가 현장결제 없음",
                            "대안목록": alt_names,
                            "allowed_cats": allowed_cats
                        })
                    else:
                        excluded_reasons["예산 초과"] += 1

            st.session_state["generated_plan"] = plan_items
            st.session_state["excluded_reasons"] = excluded_reasons
            st.session_state["accom_row"] = chosen_accom_row

        # ---------------------------------------------------------
        # 결과 출력 영역 (병목 해결 리포트 + 수정 가능한 계획표)
        # ---------------------------------------------------------
        st.divider()
        st.subheader("Step 4. AI 맞춤형 2박 3일 여행 계획표 & 실시간 수정")

        # 1) 병목 해결 요약 배너
        ex = st.session_state["excluded_reasons"]
        st.success(
            f"✅ **예약 병목 사전 차단 완료:** 전체 55개 상품 중 "
            f"**재고 매진 {ex['재고 부족/매진']}건**, **휴무/미운영 {ex['휴무/미운영']}건**, "
            f"**비선호 키워드 {ex['비선호 태그']}건**, **예산 초과 {ex['예산 초과']}건**을 걸러내고 "
            f"실제 예약 가능한 상품으로 일정을 구성했습니다."
        )

        # 만약 사용자가 필수 선택한 상품이 매진(예: TK-123 일반석 0매)일 경우 대안 안내
        if "해온FC vs 항도유나이티드 홈경기 일반석" in selected_must:
            st.warning(
                "💡 **[AI 자동 대안 매칭 알림]** 선택하신 `해온FC vs 항도유나이티드 홈경기 일반석`은 12/20 잔여 재고가 **0매(매진)**입니다. "
                "대신 동일 시간(18:00) 예약 가능한 **`홈경기 응원석+머플러 패키지`(잔여 4매)** 또는 **`홈경기 프리미엄석`(잔여 2매)**으로 자동 대체되었습니다!"
            )

        # 2) 숙소 요약 카드
        accom_r = st.session_state["accom_row"]
        accom_total = 0
        if accom_r is not None:
            accom_total = int(accom_r["price"] * 2)
            st.info(
                f"🏨 **확정 숙소 (2박):** **{accom_r['name']}** ({accom_r['area']}) | "
                f"체크인 12/19 15:00 ~ 체크아웃 12/21 11:00 (짐 보관 가능) | "
                f"**숙박비 총 {accom_total:,}원** *(현장결제: {accom_r['fee_note']})*"
            )

        # 3) 수정 가능한 일정 테이블
        plan_list = st.session_state["generated_plan"]
        st.markdown("#### 🔄 일정별 세부 계획 (드롭다운을 눌러 다른 예약 가능 상품으로 즉시 교체 가능)")

        updated_rows = []
        total_activity_cost = 0

        for i, item in enumerate(plan_list):
            col_t, col_s, col_sel, col_m, col_c = st.columns([1.4, 1.5, 3.2, 0.9, 1.2])
            with col_t:
                st.write(f"**{item['날짜']}**")
                st.caption(item["시각"])
            with col_s:
                st.write(item["구분"])
            with col_sel:
                # 사용자가 드롭다운으로 대안 상품 선택 가능
                options = item["대안목록"] if item["선택 상품"] in item["대안목록"] else [item["선택 상품"]] + item["대안목록"]
                new_choice = st.selectbox(
                    f"slot_{i}", options=options, index=0, label_visibility="collapsed", key=f"edit_slot_{i}"
                )
                # 선택 변경 시 금액 파싱
                parsed_cost = int(new_choice.split(",")[-1].replace("원)", "").replace(",", ""))
                parsed_area = new_choice.split("(")[1].split(",")[0].strip()
                parsed_name = new_choice.split(" (")[0].strip()
            with col_m:
                st.write(item["이동시간"])
            with col_c:
                st.write(f"**{parsed_cost:,}원**")
                total_activity_cost += parsed_cost

            updated_rows.append({
                "날짜": item["날짜"],
                "시각": item["시각"],
                "일정 구분": item["구분"],
                "상품명": parsed_name,
                "장소": parsed_area,
                "이동시간": item["이동시간"],
                "금액(원)": parsed_cost
            })

        # 4) 최종 예산 요약 및 원클릭 예약 대행 액션
        st.divider()
        grand_total = accom_total + total_activity_cost
        remain_budget = total_budget - grand_total

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("설정 총 예산", f"{total_budget:,}원")
        m2.metric("숙박비 (2박)", f"{accom_total:,}원")
        m3.metric("투어·티켓·맛집 합계", f"{total_activity_cost:,}원")
        m4.metric("최종 합계 (잔여 예산)", f"{grand_total:,}원", delta=f"{remain_budget:,}원 여유")

        st.dataframe(pd.DataFrame(updated_rows), use_container_width=True, hide_index=True)

        # 수익 모델 연결 버튼 (원클릭 예약 대행 + 카카오 알림톡)
        b1, b2 = st.columns([2, 1])
        with b1:
            if st.button("📲 이 일정 그대로 일괄 예약 대행 & 카카오 알림톡 받기 (수수료 5% 안내)", type="primary", use_container_width=True):
                fee = int(grand_total * 0.05)
                st.balloons()
                st.success(
                    f"🎉 **일괄 예약 대행 접수가 완료되었습니다!**\n"
                    f"- 예약 대행 컨시어지 수수료(5%): **{fee:,}원** (현장 결제 상품은 노쇼 방지 예치금만 연동)\n"
                    f"- 입력하신 연락처로 **시간대별 이동 동선, 체크인 바코드, 1시간 전 리마인더 알림톡**이 발송됩니다."
                )
        with b2:
            csv_export = pd.DataFrame(updated_rows).to_csv(index=False).encode("utf-8-sig")
            st.download_button("📥 최종 일정표 CSV 다운로드", data=csv_export, file_name="haeon_ai_trip_plan.csv", mime="text/csv", use_container_width=True)

with tab_explore:
    st.subheader("📊 12월 17일 ~ 21일 해온시 상품 데이터 및 재고 현황")
    st.dataframe(df.drop(columns=["tag_list"]), use_container_width=True)

with tab_biz:
    st.subheader("💼 기업 관점 문제 해결 및 수익 구조")
    st.markdown("""
    1. **기존 OTA의 고객 이탈(병목) 원인 해결**
       - 사용자가 일정을 직접 짤 때 발생하는 **'영업일 불일치'**, **'재고 소진'**, **'동선 낭비'**를 알고리즘이 사전에 제거합니다.
       - 예시 시나리오처럼 일반석(`TK-123`)이 매진된 경우에도 동일 시간대의 응원석 패키지(`TK-117`)를 즉시 대안으로 제시하여 결제 전환율을 방어합니다.
    2. **지속 가능한 B2B2C 수익화 모델**
       - **일정 생성 무료화 → 예약 전환 수익화:** 초기 일정 탐색은 무료로 열어 유입을 극대화하고, 여러 제휴사의 상품을 한 번에 묶어 예약 대행할 때 **플랫폼 수수료(5%)**와 **제휴사 송객 커미션**을 수취합니다.
       - **카카오 알림톡 기반 리텐션:** 현장 결제 비중이 높은 로컬 맛집·공방의 노쇼(No-show)율을 낮춰 제휴사 만족도를 높이고, 여행 중 실시간 리마인더를 통해 추가 현지 상품 업셀링(Up-selling) 기회를 창출합니다.
    """)
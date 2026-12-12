const $ = id => document.getElementById(id);
const labels = {ok:"정상",empty:"0건",review:"확인 필요",failed:"실패"};
const fields = {event_start:"행사 시작",event_end:"행사 종료",name:"대회명",race:"출발 일시",place:"출발 장소",start:"접수 시작",close:"접수 마감",fee:"참가비",registration_dates:"접수기간"};
// 261205TT004C_FIX02: 화면 날짜·시간을 한국시간 형식으로 통일한다.
const seoulTime = new Intl.DateTimeFormat("sv-SE", {
  timeZone:"Asia/Seoul", year:"numeric", month:"2-digit", day:"2-digit",
  hour:"2-digit", minute:"2-digit", second:"2-digit", hourCycle:"h23"
});
function displayTime(value) {
  // 261208TT001U_FIX03: 날짜 정밀도의 공지에 시각을 덧붙이지 않는다.
  if(/^\d{4}-\d{2}-\d{2}$/.test(value))return value;
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const parts = Object.fromEntries(seoulTime.formatToParts(date).map(p => [p.type, p.value]));
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}`;
}
function candidateValue(key, value) {
  // 261208TT001U_FIX02: 수동 저장 전후의 날짜형 접수기간은 차수·종목별 정밀도를 유지한다.
  if(key==="registration_dates" && Array.isArray(value)) return value.map(p=>p.phase+" "+p.start+" ~ "+p.close).join(" / ");
  return ["race","start","close"].includes(key) ? displayTime(value) : (value ?? "—");
}
const modeName = mode => mode === "manual" ? "수동 확인" : mode === "live" ? "실사이트" : "fixture";
let targets = [], current = null, busy = false;
const checked = new Set();
function el(tag, text) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  return n;
}
function link(text,url) {
  const a=el("a",text); a.href=url; a.target="_blank"; a.rel="noopener noreferrer"; return a;
}
async function api(path, body) {
  const res = await fetch(path, body === undefined ? {cache:"no-store"} : {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  const data=await res.json(); if(!res.ok && !data.change) throw Error(data.error || "요청 실패"); return data;
}
let selectedSport = "";
for (const sport of ["","마라톤","트라이애슬론","수영","트레일 러닝","기타"]) {
  const chip = el("button", sport || "전체");
  chip.type = "button";
  chip.value = sport;
  chip.onclick = () => {
    selectedSport = sport;
    render();
  };
  $("filter").append(chip);
  if (sport) $("editor").elements.sport.add(new Option(sport,sport));
}
function controls() {
  for (const chip of $("filter").children) {
    chip.disabled = busy;
    chip.setAttribute("aria-pressed", String(chip.value === selectedSport));
  }
  $("refresh").disabled=busy || !checked.size;
  $("save").disabled=busy;
}
function enrollment(t) {
  const e=t.enrollment;
  return [e.state,e.reason].filter(Boolean).join(" · ");
}
function render() {
  const visible=targets.filter(t=>!selectedSport || t.sport===selectedSport);
  const ids=new Set(visible.map(t=>t.id));
  for (const id of checked) if (!ids.has(id)) checked.delete(id);
  $("rows").replaceChildren(); $("empty").hidden=!!visible.length; $("count").textContent=visible.length;
  for (const t of visible) {
    const row=el("tr"), pick=el("input"); pick.type="checkbox"; pick.setAttribute("aria-label",t.name+" 선택");
    if (!t.active || !t.supported) checked.delete(t.id);
    pick.disabled=busy || !t.active || !t.supported; pick.checked=checked.has(t.id);
    pick.onchange=()=>{
      const original=targets.find(target=>target.id===current);
      const form=$("editor"), f=form.elements;
      const dirty=["name","guide","notice","instagram","sport"].some(k=>f[k].value!==(original?.[k] ?? "")) ||
        f.active.checked!==Boolean(original?.active ?? true);
      if(dirty && !window.confirm("저장하지 않은 입력을 지우고 대회를 선택할까요?")){
        pick.checked=checked.has(t.id);
        return;
      }
      if(pick.checked) checked.add(t.id); else checked.delete(t.id);
      HTMLFormElement.prototype.reset.call(form);
      controls();
    };
    const name=el("a",t.name); name.href="#manage";
    name.onclick=e=>{
      e.preventDefault();
      edit(t);
      $("details").focus();
    };
    const first=el("td"), title=el("td"), last=el("td");
    const hit = el("label"); hit.className="pick-area"; hit.append(pick); first.append(hit); title.append(name);
    const h=t.history[0];
    last.textContent=!t.active?"비활성 · 선택 불가":!t.supported?"수집 미지원":h?(labels[h.status] || h.status):"검증 전";
    if (!t.supported) last.append(el("small","등록 원본 URL 확인 필요"));
    if (h) last.append(el("small",displayTime(h.at)+" · "+modeName(h.mode)));
    const production=el("td");
    // 261209TT001U_FIX02: 모바일에서도 보이는 대회명 셀에 실제 누락 항목을 순서대로 표시한다.
    const missing=missingFields(t.production);
    if(missing.length){
      const notes=el("div");notes.className="list-missing";
      for(const item of missing) notes.append(el("small",item));
      title.append(notes);
    }
    if(!missing.length || t.production.status!=="확인 필요"){
      const result=el("span","최근 수집 "+t.production.status); result.className="badge"; production.append(result);
    }
    production.append(el("small",t.confirmed.edition ? "마지막 확정 "+(t.confirmed.display_edition ? t.confirmed.display_edition+"회차":"행사") : "마지막 확정값 없음"));
    const scheduled=el("span",enrollment(t)); scheduled.className="badge enrollment"; title.append(scheduled);
    production.append(el("small",[t.production.at && displayTime(t.production.at), t.production.reason].filter(Boolean).join(" · ")));
    row.append(first,title,el("td",t.active?"활성":"비활성"),last,production); $("rows").append(row);
  }
  controls(); details(targets.find(t=>t.id===current));
}
function edit(t) {
  current=t.id; const f=$("editor").elements;
  for(const k of ["name","guide","notice","instagram"]) f[k].value=t[k] ?? "";
  f.sport.value=t.sport || ""; f.active.checked=!!t.active; $("formTitle").textContent="대회 수정"; $("save").textContent="저장"; $("reset").hidden=false;$("remove").hidden=false;
  details(t);
}
function courseTable(box, rows) {
  if (!rows.length) return;
  const wrap=el("div"), table=el("table"), head=el("tr");
  wrap.className="scroll"; wrap.tabIndex=0;
  for (const name of ["코스","대회일","접수 시작","접수 마감","참가비"]) head.append(el("th",name));
  table.append(head);
  for (const r of rows) {
    const tr=el("tr");
    // 261207TT001U_FIX02: 차수별 날짜를 시각 변환 없이 표시한다.
    const calendar = field => (r.registration_dates || []).map(p =>
      p.phase+" "+p[field]+(p[field].length===5?" (연도 미확인)":"")+" · 시각 미공개").join(" / ");
    for (const value of [r.course,r.race || [r.event_start,r.event_end].filter(Boolean).join(" ~ "),r.start || calendar("start"),r.close || calendar("close"),r.fee == null ? null : r.fee.toLocaleString("ko-KR")+"원"]) {
      tr.append(el("td",value?.includes("T") ? displayTime(value) : value || "미확인"));
    }
    table.append(tr);
  }
  wrap.append(table); box.append(wrap);
}
// 261209TT001U_FIX02: 기타 검토 및 기술 장애를 목록과 상세 양쪽에서 단순 누락과 구분한다.
function canShowMissing(batch) {
  if (batch.show_missing===false || !["성공","확인 필요"].includes(batch.status) || batch.failures?.length ||
      /불일치|연결 확인|날짜 순서|조회 진행 중/.test(batch.reason || "")) return false;
  const rows=batch.observed || [];
  return rows.length>0 && !rows.some(r=>Object.keys(r.conflict_sources || {}).length ||
      Object.values(r.notes || {}).includes("근거 불일치") ||
      r.diagnostics?.some(d=>d.kind==="날짜 순서 오류") ||
      r.registration_dates?.some(p=>/불일치|순서 오류/.test(p.issue || "")));
}
// 261209TT001U_FIX02: 종목별 접수 한쪽이 명시적으로 미공개일 때 확인된 반대쪽 값과 구분한다.
function missingPeriodDetails(batch) {
  const details=new Set();
  for(const r of batch.observed || []){
    if(["공통","대회","미확인","미공개","본접수"].includes(r.course)) continue;
    for(const [key,label] of [["start","시작일"],["close","마감일"]]){
      const message=r.course+" 접수 "+label+" 미확인";
      if((r.notes?.[key]==="미공개" || batch.reason===message) && !r[key] &&
          !r.registration_dates?.some(p=>p[key])) details.add(message);
    }
  }
  return [...details];
}
function missingFields(batch) {
  if(!canShowMissing(batch)) return [];
  const rows=batch.observed;
  const has=(key,r)=>r[key]!=null && !r.invalid?.includes(key);
  const knownCourse=r=>!["공통","대회","미확인","미공개","본접수"].includes(r.course) && !r.invalid?.includes("course");
  return [["대회일자",rows.some(r=>has("race",r)||has("event_start",r))],
    ["접수기간",!missingPeriodDetails(batch).length && rows.some(r=>has("start",r)||has("close",r)||r.registration_dates?.some(p=>!p.issue && p.precision==="date"))],
    ["코스",rows.some(knownCourse)],["참가비",rows.some(r=>has("fee",r))]]
    .filter(([,known])=>!known).map(([field])=>field+" 미확인");
}
function batchDetails(box, batch) {
  // 261209TT001U_FIX02: 공통 상태만 생략하고 저장된 접수 사유와 확인된 시작·마감 구분을 보존한다.
  const missing=missingFields(batch);
  const reason=batch.reason;
  const summary=[batch.status==="확인 필요" ? "" : batch.status,
    missing.length && reason==="공식 자료 확인 필요" ? "" : reason,
    batch.at && displayTime(batch.at)+" KST"].filter(Boolean);
  box.append(el("h3","운영 배치 결과"),el("p",summary.join(" · ")));
  for(const field of missing){
    let labels=[field];
    if(field==="접수기간 미확인"){
      const scoped=missingPeriodDetails(batch);
      if(scoped.length) labels=scoped.filter(label=>label!==reason);
      else if(reason==="접수 연도 미확인") labels=[field+" · 연도 미확인"];
    }
    for(const label of labels){
      const note=el("p",label);note.className="missing-field";box.append(note);
    }
  }
  for(const failure of batch.failures || []) box.append(link(failure.kind+" · "+displayTime(failure.at)+" · 공식 출처",failure.url));
  for (const [heading, rows] of [["이번 관측",batch.observed],["마지막 확정값",batch.confirmed]]) {
    const group=el("details");group.className="batch-values";group.open=true;box.append(group);
    group.append(el("summary",heading + (rows === batch.confirmed && batch.edition ? " · "+(rows.find(r=>r.core_guide)?.display_edition || (rows.some(r=>r.core_guide)?"회차 미공개":batch.edition)) : "")));
    if (!rows?.length) group.append(el("p","자료 없음"));
    courseTable(group,rows || []);
    for (const r of rows || []) {
      const item=el("article",r.course);
      if (rows === batch.observed) for (const review of r.reviews || []) {
        const form=el("form");
        form.append(el("h5",review.edition+"회 · "+r.course+" "+fields[review.field]+" · "+review.status));
        if(review.at) form.append(el("p","조회 시각 "+displayTime(review.at)+" KST"));
        form.append(el("p",review.kind+" · 대회일 "+displayTime(review.race)));
        const choices=el("select"); choices.add(new Option("채택할 근거 선택",""));
        review.candidates.forEach((p,i)=>{
          const value=candidateValue(review.field,p.value);
          form.append(link(value+" · 공식 출처",p.url),el("br"));
          if (review.field==="start" && p.value && review.race && new Date(p.value)>new Date(review.race)) form.append(el("p","접수 시작일이 대회일 이후입니다."));
          if(review.valid[i]) choices.add(new Option(value+" · "+p.url,i));
        });
        const action=el("select"),reason=el("input"),save=el("button","판단 저장");
        for(const a of ["판단 선택","주최 측 오기입","배치 오류","판단 보류"]) action.add(new Option(a,a));
        reason.placeholder="판단 사유"; reason.required=true;
        if(review.reason) form.append(el("p",review.reason));
        form.append(action,choices,reason,save);
        form.onsubmit=async e=>{
          e.preventDefault();
          try {
            await api("/api/review",{target:current,key:review.key,revision:review.revision,action:action.value,
              choice:action.value==="주최 측 오기입" && choices.value!=="" ? Number(choices.value):null,reason:reason.value});
            await reload();
          } catch(error){alert(error.message);await reload();}
        };
        item.append(form);
      }
      // 261208TT001U_FIX03: 보류한 항목마다 충돌 값과 원문을 함께 표시한다.
      for(const [key,proofs] of Object.entries(r.conflict_sources || {})){
        item.append(el("p",(fields[key] || key)+" · 확인 필요"));
        for(const proof of proofs)item.append(link(proof.value || "미확인",proof.url)," ");
      }
      if (rows === batch.observed) for(const d of r.diagnostics || []) {
        item.append(el("p",(fields[d.field] || d.field)+" · "+d.kind+(d.value?" · "+displayTime(d.value):"")));
        if(d.url) item.append(link("공식 자료",d.url));
      }
      for(const p of r.registration_dates || []) {
        const evidence=el("p",p.phase+" · "+p.audience+" 신청 · "+p.start+" ~ "+p.close+
          (p.precision==="month-day"?" · 연도 미확인":"")+" · 시각 미공개"+(p.issue?" · "+p.issue:"")+" · ");
        evidence.append(link("공식 원문 "+p.raw,p.source));
        if(p.year_source) evidence.append(" · ",link("연도 근거",p.year_source));
        item.append(evidence);
      }
      if(!r.registration_dates?.length) for(const period of r.periods || []) item.append(el("p","접수기간 "+period+" (연도·시각 미확인)"));
      if (r.general_close) item.append(el("p","전체 마감 안내 "+r.general_close+" (연도 미확인)"));
      const sources = new Map();
      const names = {...fields, course:"코스",edition:"회차",event_start:"행사 시작",event_end:"행사 종료",start_text:"접수 안내",general_close_text:"전체 마감",registration_periods:"접수기간",registration_dates:"날짜형 신청기간"};
      for (const [key,note] of Object.entries(r.notes)) item.append(el("p",names[key]+" · "+note));
      for (const [key,url] of Object.entries(r.sources)) sources.set(url,[...(sources.get(url)||[]),names[key]]);
      for (const [url,labels] of sources) item.append(link(labels.join("·")+" 출처",url)," ");
      group.append(item);
    }
  }
}
function details(t) {
  const box=$("details"); box.replaceChildren(); box.className="";
  if(!t) return;
  box.className="race-detail";
  const {edition,rows}=t.confirmed;
  const records=Object.entries(rows);
  const batchRows=edition===t.production.edition ? (t.production.confirmed || []) : [];
  const values=(key)=>[...new Set(records.flatMap(([,r])=>r[key]?.value!=null && !r[key].conflict ? [r[key].value] : []))];
  // 261209TT001U_FIX01: 하나의 데이터와 컨트롤을 모바일 순서로 만들고 넓은 화면에서만 재배치한다.
  // 261209TT001U_FIX03: 결과가 길어져도 상단 카드의 높이가 변하지 않도록 형제 영역으로 구성한다.
  const introduction=el("section");
  const layout=el("section"), cards=el("div"), sidebar=el("div"), actions=el("div"), results=el("div");
  layout.className="detail-layout panel";
  cards.className="detail-cards";
  sidebar.className="detail-sidebar";
  actions.className="detail-actions";
  results.className="detail-results panel";
  const card=(mark,title,desktopTitle,main,sub=[])=>{
    const section=el("section"), icon=el("span"), body=el("div");
    section.className="detail-card";section.dataset.kind=mark;icon.className="detail-icon";icon.setAttribute("aria-hidden","true");
    const shape={calendar:"M4 5h16v15H4z M8 3v4 M16 3v4 M4 10h16",pin:"M12 21s7-7.2 7-12a7 7 0 0 0-14 0c0 4.8 7 12 7 12z M14.5 9a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z",route:"M6 18h9a4 4 0 0 0 0-8h-5a3.5 3.5 0 0 1 0-7h7 M5 16a2 2 0 1 0 0 4 2 2 0 0 0 0-4z M19 1a2 2 0 1 0 0 4 2 2 0 0 0 0-4z",clock:"M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z M12 6v6l4 2"};
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg"),path=document.createElementNS(svg.namespaceURI,"path");
    svg.setAttribute("viewBox","0 0 24 24");path.setAttribute("d",shape[mark]);svg.append(path);icon.append(svg);
    const heading=el("h3"), narrow=el("span",title), wide=el("span",desktopTitle);
    narrow.className="detail-narrow-label";wide.className="detail-wide-label";heading.append(narrow,wide);
    body.append(heading,el("strong",main || "미확인"));
    for(const line of sub) body.append(el("small",line));
    section.append(icon,body);cards.append(section);
  };
  introduction.className="detail-introduction";
  // 261209TT001U_FIX03: 제목을 본문에서 분리해 좌우 정보가 같은 행에서 시작하게 한다.
  introduction.append(el("h2","대회 상세"),el("p",t.name));
  layout.append(introduction,cards,sidebar);sidebar.append(actions);box.append(layout,results);
  const dates=[...new Set([...values("event_start"),...values("race")].map(v=>displayTime(v).slice(0,10)))];
  card("calendar","언제?","대회일",dates.join(" · "),[...new Set(batchRows.flatMap(r=>[r.meeting && "집결 "+r.meeting,r.departure && "출발 "+r.departure].filter(Boolean)).concat(values("race").filter(v=>v.includes("T")).map(v=>"출발 "+displayTime(v).slice(11,16))))]);
  card("pin","어디서?","장소",[...new Set(batchRows.map(r=>r.place).filter(Boolean))].join(" · "),[...new Set(batchRows.map(r=>r.address).filter(Boolean))]);
  const names=[...new Set([...records.map(([c])=>c),...batchRows.map(r=>r.course)])].filter(c=>!["공통","대회","미확인","미공개","본접수"].includes(c));
  card("route","어떤 코스?","코스",names.join(" · "));
  const periods=[], fees=[];
  for(const [course,r] of records){
    const label=course==="공통" ? "" : course+" ";
    for(const [key,title] of [["start","시작"],["close","마감"]]){
      if(r[key]?.value && !r[key].conflict) periods.push(label+title+" "+displayTime(r[key].value));
    }
    if(r.registration_dates?.value && !r.registration_dates.conflict)
      for(const period of r.registration_dates.value) periods.push(label+period.phase+" "+period.start+" ~ "+period.close);
    if(r.fee?.value!=null && !r.fee.conflict) fees.push(label+"참가비 "+r.fee.value.toLocaleString("ko-KR")+"원");
  }
  card("clock","접수는?","접수기간",periods.shift(),[...periods,...fees,...(missingFields(t.production).includes("참가비 미확인")?["참가비 미확인"]:[])]);
  const links=el("section");links.className="detail-links";links.append(el("h3","바로가기"));
  for(const [key,title] of [["guide","대회 요강 바로가기"],["notice","대회 공지 바로가기"],["instagram","인스타그램 바로가기"]]){
    if(t[key]) links.append(link(title,t[key]));
  }
  actions.append(links);
  if(edition){
    // 261209TT001U_FIX03: PC 신청 제목을 분리하고 모바일과 체크박스 이름을 유지한다.
    const application=el("section"), title=el("h3","내가 신청한 대회");
    application.className="detail-application";
    const control=el("label"), input=el("input");
    input.setAttribute("aria-label",title.textContent);
    const mobileLabel=el("span"," 내가 신청한 대회"), desktopLabel=el("span","신청 완료");
    mobileLabel.className="detail-narrow-label";desktopLabel.className="detail-wide-label";
    control.append(mobileLabel,desktopLabel);
    input.type="checkbox";input.checked=t.applied;
    input.onchange=async()=>{input.disabled=true;try{await api("/api/application",{id:t.id,guide:t.guide,notice:t.notice,edition,applied:input.checked});t.applied=input.checked;}catch(err){input.checked=t.applied;$("message").textContent=err.message;}finally{input.disabled=false;}};
    control.prepend(input);application.append(title,control);actions.append(application);
  }
  // 261209TT001U_FIX03: 기존 링크와 체크 다음에 승인된 수집 안내 세 줄을 표시한다.
  const guidance=el("section"), instructions=el("ul");
  guidance.className="detail-guidance";
  for(const line of ["대회 정보는 하루 3회 데이터 자동 수집","신규 등록은 등록 즉시 정보 수집","수동으로 수집이 필요한 경우 대회 체크 후 정보 갱신"]){
    instructions.append(el("li",line));
  }
  guidance.append(el("h3","꼭 알아두기"),instructions);sidebar.append(guidance);
  if(t.review_history?.length) {
    sidebar.append(el("h3","항목별 판단 이력"));
    for(const d of t.review_history) sidebar.append(el("p",d.edition+"회 · "+d.course+" "+fields[d.field]+" · "+d.action+
      " · "+d.reason+" · "+displayTime(d.at)+(d.selected?" · "+candidateValue(d.field,d.selected.value):"")));
  }
  batchDetails(results,t.production);
}
let targetRequest=0;
async function reload() {
  const request=++targetRequest;
  try {
    const fresh=await api("/api/targets");
    if(request!==targetRequest)return;
    if($("message").textContent.startsWith("재조회 실패 · "))$("message").textContent="";
    targets=fresh;
    render();
  } catch(error) {
    if(request===targetRequest)throw error;
  }
}
$("remove").onclick=async ()=>{
  if(!current || busy || !window.confirm("대회를 등록 목록에서 삭제할까요?")) return;
  try {
    await api("/api/delete",{id:current});
    checked.delete(current);
    HTMLFormElement.prototype.reset.call($("editor"));
    await reload();
  } catch(e){$("message").textContent=e.message;}
};
$("editor").onreset=()=>{current=null;$("formTitle").textContent="대회 등록";$("save").textContent="등록";$("reset").hidden=true;$("remove").hidden=true;details(null);};
$("editor").onsubmit=async e=>{
  e.preventDefault();const f=e.target.elements;
  try {
    const draft={id:current,name:f.name.value,guide:f.guide.value,notice:f.notice.value,instagram:f.instagram.value,sport:f.sport.value,active:f.active.checked};
    let r=await api("/api/targets",draft);
    // 261205TT004C_FIX01: 서버가 식별한 원본 차이를 표시하고 명시적 확인 후 새 등록을 요청한다.
    if(r.change){
      const change=r.change, dialog=$("confirmSource");
      $("promptText").textContent=change.domain_changed
        ? "대회 주소가 다른 도메인으로 바뀌었어요. 기존 대회의 수집 주소를 변경할까요?"
        : "같은 수집 원본인지 확인할 수 없습니다. 기존 대회의 수집 주소를 변경할까요?";
      $("addresses").textContent=["요강","공지"].map((label,i)=>
        label+" 기존: "+change.previous[i]+"\n"+label+" 변경: "+change.proposed[i]).join("\n");
      dialog.returnValue="cancel";
      const closed=new Promise(resolve=>dialog.addEventListener("close",resolve,{once:true}));
      dialog.showModal(); await closed;
      if(dialog.returnValue!=="create") return;
      r=await api("/api/targets",{...draft,confirmation:change.token});
      if(r.change) throw Error("주소 변경을 다시 확인하세요.");
    }
    if (draft.id !== r.result) HTMLFormElement.prototype.reset.call($("editor"));
    await reload(); $("message").textContent="저장했습니다.";
  } catch(e) {$("message").textContent=e.message;}
};
let previewToken=null;
function observation(box,r) {
  const item=el("article");
  item.append(el("strong",r.name+" · "+r.status),el("small",displayTime(r.at)+" KST"),r.source ? link("대회 요강",r.source) : "");
  if(r.observed?.length){item.append(el("h4","이번 관측 · 회차 "+(("display_edition" in r ? r.display_edition:r.edition) || "미공개")));courseTable(item,r.observed);}
  // 261208TT001U_FIX02: 연도 보완이나 불일치를 수동 저장 전에 두 원문과 함께 확인한다.
  for(const row of r.observed || []) for(const period of row.registration_dates || []) {
    if(period.year_source) item.append(el("p",row.course+" · "+period.phase+" · "+(period.issue || "접수 연도 근거")),
      link("공식 요강",period.source)," · ",link("연도 근거",period.year_source));
  }
  if(r.label_changed)item.append(el("p","공식 회차 표기 · 제"+r.display_edition+"회"));
  for(const issue of r.issues) item.append(el("p",issue));
  for(const c of r.changes) {
    item.append(el("p",c.course+" · "+(fields[c.field] || c.field)+" · "+(c.before == null ? "기존값 없음" : candidateValue(c.field,c.before))+" → "+candidateValue(c.field,c.after)),link("확인 원문",c.source),el("small",displayTime(c.at)+" KST"));
  }
  box.append(item);
}
function clearPreview(){
  previewToken=null;busy=false;$("preview").hidden=true;$("confirmPreview").disabled=true;render();
}
function cancelPreview(){
  const token=previewToken;
  clearPreview();
  if(token) api("/api/cancel",{token}).catch(()=>{});
  $("message").textContent="미리보기를 취소했습니다.";
}
$("cancelPreview").onclick=cancelPreview;
$("refresh").onclick=async ()=>{
  if(busy||!checked.size)return;
  const token=crypto.randomUUID(); previewToken=token;busy=true;render();
  $("preview").hidden=false;$("observations").replaceChildren();$("message").textContent="조회 중…";
  try {
    const {result}=await api("/api/refresh",{ids:[...checked],token});
    if(previewToken!==token)return;
    for(const r of result) observation($("observations"),r);
    $("confirmPreview").disabled=!result.some(r=>r.changes.length || r.label_changed);
    $("message").textContent=result.length+"개 대회 조회 완료";
  } catch(e){if(previewToken===token){clearPreview();$("message").textContent=e.message;}}
};
$("confirmPreview").onclick=async ()=>{
  const token=previewToken;if(!token)return;
  $("confirmPreview").disabled=true;$("cancelPreview").disabled=true;
  try {
    const {result}=await api("/api/confirm",{token}); clearPreview();await reload();
    $("message").textContent=result+"개 대회 수동 확인 저장";
  } catch(e){clearPreview();$("message").textContent=e.message;}
  finally{$("cancelPreview").disabled=false;}
};
function tab() {
  const page=location.hash.startsWith("#record") || location.hash==="#reviews" ? "#records" : location.hash==="#dashboard" ? "#dashboard" : "#manage";
  if(page!=="#manage" && previewToken && !$("cancelPreview").disabled) cancelPreview();
  $("manage").hidden=page!=="#manage"; $("placeholder").hidden=true; $("personal").hidden=page==="#manage";
  for(const a of document.querySelectorAll("nav a")){
    if(a.hash===page){a.setAttribute("aria-current","page");$("placeholder").firstElementChild.textContent=a.textContent;}
    else a.removeAttribute("aria-current");
  }
}
function enterTab(){
  tab();
  if($("manage").hidden){targetRequest++;return;}
  reload().catch(e=>{$("message").textContent="재조회 실패 · "+e.message;});
}
document.addEventListener("click",event=>{
  const a=event.target.closest('a[href^="#"]');
  if(!a || a.hash!==location.hash || event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)return;
  if(!["#dashboard","#manage","#records"].includes(a.hash))return;
  event.preventDefault();
  window.dispatchEvent(new Event("menu-refresh"));
});
addEventListener("menu-refresh",enterTab);
addEventListener("hashchange",enterTab);
enterTab();

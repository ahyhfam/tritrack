const $ = id => document.getElementById(id);
const labels = {ok:"정상",empty:"0건",review:"확인 필요",failed:"실패"};
const fields = {event_start:"행사 시작",event_end:"행사 종료",name:"대회명",race:"출발 일시",place:"출발 장소",start:"접수 시작",close:"접수 마감",fee:"참가비"};
// 261205TT004C_FIX02: 화면 날짜·시간을 한국시간 형식으로 통일한다.
const seoulTime = new Intl.DateTimeFormat("sv-SE", {
  timeZone:"Asia/Seoul", year:"numeric", month:"2-digit", day:"2-digit",
  hour:"2-digit", minute:"2-digit", second:"2-digit", hourCycle:"h23"
});
function displayTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const parts = Object.fromEntries(seoulTime.formatToParts(date).map(p => [p.type, p.value]));
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}`;
}
function candidateValue(key, value) {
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
  const res = await fetch(path, body === undefined ? {} : {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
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
  return ["예약 "+e.state,e.reason].filter(Boolean).join(" · ");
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
      const dirty=["name","guide","notice","sport"].some(k=>f[k].value!==(original?.[k] ?? "")) ||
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
    if (!t.supported) last.append(el("small","연결된 수집기 없음"));
    if (h) last.append(el("small",displayTime(h.at)+" · "+modeName(h.mode)));
    const production=el("td");
    const result=el("span","최근 수집 "+t.production.status); result.className="badge"; production.append(result);
    production.append(el("small",t.confirmed.edition ? "마지막 확정 "+t.confirmed.edition+"회차" : "마지막 확정값 없음"));
    const scheduled=el("span",enrollment(t)); scheduled.className="badge enrollment"; production.prepend(scheduled);
    production.append(el("small",[t.production.at && displayTime(t.production.at), t.production.reason].filter(Boolean).join(" · ")));
    row.append(first,title,el("td",t.active?"활성":"비활성"),last,production); $("rows").append(row);
  }
  controls(); details(targets.find(t=>t.id===current));
}
function edit(t) {
  current=t.id; const f=$("editor").elements;
  for(const k of ["name","guide","notice"]) f[k].value=t[k];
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
function batchDetails(box, batch) {
  box.append(el("h3","운영 배치"), el("p",[batch.status, batch.reason, batch.at && displayTime(batch.at)+" KST"].filter(Boolean).join(" · ")));
  for(const failure of batch.failures || []) box.append(link(failure.kind+" · "+displayTime(failure.at)+" · 공식 출처",failure.url));
  for (const [heading, rows] of [["이번 관측",batch.observed],["마지막 확정값",batch.confirmed]]) {
    box.append(el("h4",heading + (rows === batch.confirmed && batch.edition ? " · "+batch.edition : "")));
    if (!rows?.length) box.append(el("p","자료 없음"));
    courseTable(box,rows || []);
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
      box.append(item);
    }
  }
}
function details(t) {
  const box=$("details"); box.replaceChildren(); box.className="";
  if(!t) return;
  box.className="panel";
  const {edition,rows}=t.confirmed;
  const records=Object.entries(rows);
  const representative=records.map(([,r])=>r.race).find(Boolean) ||
    records.map(([,r])=>r.event_start).find(Boolean);
  box.append(el("h2",t.name),el("p",enrollment(t)),el("p",t.supported?"수동 검증 지원":"수동 검증 미지원"));
  const summary=el("p",(edition ? "회차 "+edition : "회차 미확인")+" · 대회일 ");
  if(representative?.conflict) summary.append("기준값 충돌");
  else if(representative){
    summary.append(representative.value.slice(0,10)+" · "+representative.origin+" · "+displayTime(representative.at));
    if(representative.source) summary.append(" ",link("확인 원문",representative.source));
  } else summary.append("미확인");
  box.append(summary,link("대회 요강 URL",t.guide)," · ",link("대회 공지 URL",t.notice));
  if(edition){
    const control=el("label"," 내가 신청한 대회"), input=el("input");input.type="checkbox";input.checked=t.applied;
    input.onchange=async()=>{input.disabled=true;try{await api("/api/application",{id:t.id,guide:t.guide,notice:t.notice,edition,applied:input.checked});t.applied=input.checked;}catch(err){input.checked=t.applied;$("message").textContent=err.message;}finally{input.disabled=false;}};
    control.prepend(input);box.append(control);
  }
  if(records.length){
    box.append(el("h3","종목별 마지막 확정값"));
    const calendarRows=edition===t.production.edition ? t.production.confirmed || [] : [];
    courseTable(box,records.map(([course,r])=>({course,
      registration_dates:calendarRows.find(row=>row.course===course)?.registration_dates,...Object.fromEntries(
      Object.entries(r).map(([field,record])=>[field,record.conflict ? null : record.value]))})));
    for(const [course,r] of records) for(const [field,record] of Object.entries(r)){
      const item=el("p",course+" · "+fields[field]+" · ");
      if(record.conflict) item.append("기준값 충돌 · ");
      for(const v of record.alternatives || [record]){
        item.append(v.origin+" "+candidateValue(field,v.value)+" · "+displayTime(v.at)+" ");
        if(v.source) item.append(link("원문",v.source)," ");
      }
      box.append(item);
    }
  }
  if(t.review_history?.length) {
    box.append(el("h3","항목별 판단 이력"));
    for(const d of t.review_history) box.append(el("p",d.edition+"회 · "+d.course+" "+fields[d.field]+" · "+d.action+
      " · "+d.reason+" · "+displayTime(d.at)+(d.selected?" · "+candidateValue(d.field,d.selected.value):"")));
  }
  box.append(el("h3","기존 웹 수집 일정"));
  if(!t.schedules.length) box.append(el("p","저장된 일정이 없습니다."));
  for(const s of t.schedules) {
    const item=el("article"); item.append(el("strong","제"+s.edition+"회 · "+s.course+" · "+modeName(s.mode)),
      el("p",displayTime(s.race)+" · "+s.place),el("p","접수 "+displayTime(s.start)+" ~ "+displayTime(s.close)+" · "+s.fee.toLocaleString("ko-KR")+"원"),link("원문",s.source)); box.append(item);
  }
  box.append(el("h3","웹 수동 검증 이력 및 알림 후보"));
  if(!t.history.length) box.append(el("p","검증 이력이 없습니다."));
  for(const h of t.history) {
    if(h.mode==="manual"){
      box.append(el("h4","수동 확인 · "+displayTime(h.at)));
      observation(box,h);
      continue;
    }
    const item=el("article"); item.append(el("strong",labels[h.status]+" · "+modeName(h.mode)),el("small",displayTime(h.at)));
    if(h.error) item.append(el("p",h.error));
    if(h.status==="empty") item.append(el("p","원문에 등록된 대회가 없습니다."));
    for(const r of h.review||[]) item.append(el("p",r.course+" · "+r.reason),link("확인 원문",r.source));
    for(const c of h.candidates) {
      item.append(el("h4",(c.kind==="new"?"신규 회차":"일정 변경")+" · 제"+c.edition+"회"));
      if(c.kind==="new") for(const [course,v] of Object.entries(c.after))
        item.append(el("p",course+" · 등록 전 → "+Object.entries(v).map(([k,x])=>(fields[k]||k)+" "+candidateValue(k,x)).join(" · ")));
      else for(const [k,v] of Object.entries(c.changes))
        item.append(el("p",c.course+" · "+(fields[k]||k)+" "+candidateValue(k,v.before)+" → "+candidateValue(k,v.after)));
      item.append(link("후보 원문",c.source));
    }
    if(!h.candidates.length) item.append(el("small","알림 후보 0건")); box.append(item);
  }
  batchDetails(box,t.production);
}
async function reload() { targets=await api("/api/targets"); render(); }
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
    const draft={id:current,name:f.name.value,guide:f.guide.value,notice:f.notice.value,sport:f.sport.value,active:f.active.checked};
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
  item.append(el("strong",r.name+" · "+r.status),el("small",displayTime(r.at)+" KST"),link("대회 요강",r.source));
  if(r.observed?.length){item.append(el("h4","이번 관측 · 회차 "+(r.edition || "미확인")));courseTable(item,r.observed);}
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
    $("confirmPreview").disabled=!result.some(r=>r.changes.length);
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
onhashchange=tab;tab();reload().catch(e=>{$("message").textContent=e.message;});

/* Private record views share the manager's loopback-only HTTP API. */
(() => {
  const root = $("personal");
  const today = () => displayTime(new Date()).slice(0,10);
  let month = today().slice(0,7), generation = 0;
  const titleAssets = new Map([
    ["월별 대회 캘린더","calendar"], ["코스별 모집 정원","capacity"], ["접수 현황","registration"],
    ["장비 가격","equipment"], ["최근 대회기록","recent"]
  ]);
  const section = title => {
    const box = el("section"); box.className="panel record-panel";
    const heading=el("h2",title);if(titleAssets.has(title))heading.dataset.titleAsset=titleAssets.get(title);
    box.append(heading);return box;
  };
  const localLink = (label,hash) => Object.assign(el("a",label),{href:hash});
  const button = (label,action) => {
    const b=el("button",label); b.type="button"; b.onclick=action; return b;
  };
  function card(r) {
    const a=localLink("", "#record/"+r.id); a.className="record-card";
    a.append(certificate({...r,url:""}));
    a.append(el("strong",r.name),el("span",r.course+" · "+r.net)); return a;
  }
  // 261207TT002C_FIX01: 상세·저장 전 미리보기에서 원본 장식과 실제 기록을 분리해 같은 템플릿을 쓴다.
  function certificate(r) {
    // 261207TT002C_FIX04: 모든 화면에서 업로드한 기록증을 우선하고 없으면 직접 입력 템플릿을 쓴다.
    if(r?.certificate){
      const box=el("div");box.className="uploaded-certificate";
      box.append(Object.assign(el("img"),{src:r.certificate,alt:"업로드한 대회 기록증"}));
      if(r.url)box.append(link("원본 보기",r.url));
      return box;
    }
    const box=section("대회 기록증"),heading=box.querySelector("h2");
    box.classList.add("record-certificate");
    const decoration=(asset,kind)=>Object.assign(el("img"),{
      src:"/approved-002c/certificate-"+asset+".png",alt:"",className:kind
    });
    heading.before(decoration("emblem","certificate-emblem"));
    // 261207TT002C_FIX02: 입력 전에는 승인된 장식만 있는 기록증을 같은 위치에 둔다.
    if (!r) {
      heading.remove();
      box.classList.add("empty-certificate");
      box.setAttribute("aria-hidden","true");
      return box;
    }
    box.append(el("h3",r.name),el("p",[r.edition,r.date,r.course].filter(Boolean).join(" · ")));
    if(r.bib) box.append(el("p","배번호 "+r.bib));
    const net=el("p");net.className="net-time";net.append(el("span","넷타임"),el("strong",r.net));box.append(net);
    if(r.gun){const gun=el("p");gun.className="gun-time";gun.append(el("span","건타임"),el("strong",r.gun));box.append(gun);}
    box.append(decoration("medal","certificate-medal"));
    if(r.url){const original=link("원본 보기",r.url);original.className="certificate-original";box.append(original);}
    return box;
  }
  // 261207TT002C_FIX05: 등록 미리보기와 저장된 상세에서 같은 배번호형 메모를 표시한다.
  function memoCard(text) {
    const panel=section(text ? "레이스 메모" : "");
    panel.classList.add("race-memo");
    panel.dataset.artwork="memo-pins";
    if(text)panel.append(el("p",text));
    else {
      panel.classList.add("preview-placeholder");
      panel.setAttribute("aria-hidden","true");
    }
    return panel;
  }
  function detail(r) {
    const grid=el("div"), side=el("div"); grid.className="record-grid";
    grid.append(certificate(r),side);
    if(r.photos.length) {
      const box=section("대회 사진"), hero=el("img"); hero.src=r.photos[0];hero.alt="대회 사진 1";hero.className="record-hero";box.append(hero);
      if(r.photos.length>1)r.photos.forEach((src,i)=>{const b=button("사진 "+(i+1),()=>{hero.src=src;hero.alt=b.ariaLabel;});b.ariaLabel="사진 "+(i+1);const img=el("img");img.src=src;img.alt="";b.replaceChildren(img);b.className="thumb";box.append(b);});
      side.append(box);
    }
    if(r.memo)side.append(memoCard(r.memo));
    return grid;
  }
  function editor() {
    const grid=el("div"),form=el("form"),preview=el("div"),status=el("p");
    grid.className="record-grid";form.className="panel";status.setAttribute("role","status");
    const inputs={};
    // 261207TT002C_FIX06: 필수값 누락도 submit에서 버튼 옆 안내와 첫 오류 포커스로 처리한다.
    form.noValidate=true;
    function field(key,title,type="text") {
      const label=el("label",title), input=el(type==="textarea"?"textarea":"input");
      if(type!=="textarea") input.type=type;
      input.name=key;label.append(input);form.append(label);inputs[key]=input;return input;
    }
    // 261207TT002C_FIX02: 등록은 직접 입력으로 시작하며 배번호와 회차도 직접 작성한다.
    for(const [key,title,type] of [["name","대회명"],["edition","회차"],["date","대회일","date"],["course","참가 종목"],["bib","배번호"],["net","넷타임 (시:분:초)"],["gun","건타임 (선택)"]]) field(key,title,type);
    for(const k of ["name","date","course","net"]) inputs[k].required=true;
    const files=field("upload","사진 선택 (최대 5장)","file");files.accept="image/jpeg,image/png";files.multiple=true;
    // 261207TT002C_FIX04: 기록증 한 장은 사진 모음과 별도로 선택·교체·제거한다.
    const upload=field("certificate","기록증 업로드 (선택)","file");
    upload.accept="image/jpeg,image/png";
    const remove=button("기록증 제거",()=>{upload.value="";updateCertificate();});
    remove.hidden=true;form.append(remove);
    let certificateUrl="", certificateError="", loading=false;
    function readImage(file){
      return new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(reader.result);
        reader.onerror=()=>reject(Error("이미지를 읽을 수 없습니다."));
        reader.readAsDataURL(file);
      });
    }
    async function updateCertificate(){
      const file=upload.files[0];
      certificateUrl="";certificateError="";loading=Boolean(file);remove.hidden=!file;
      invalidate();status.textContent="";
      if(!file)return;
      try{
        if(!["image/jpeg","image/png"].includes(file.type)||file.size>2097152)throw Error("기록증은 2MiB 이하 JPEG/PNG 한 장을 선택하세요.");
        const url=await readImage(file),img=new Image();
        img.src=url;await img.decode();
        if(img.naturalWidth*img.naturalHeight>12000000)throw Error("기록증은 최대 1200만 화소까지 지원합니다.");
        if(upload.files[0]===file)certificateUrl=url;
      }catch(error){
        if(upload.files[0]!==file)return;
        certificateError="기록증을 확인하세요. "+error.message;status.textContent=certificateError;upload.focus();
      }finally{
        if(upload.files[0]===file||!upload.files.length){loading=false;invalidate();}
      }
    }
    upload.onchange=updateCertificate;
    const memo=field("memo","레이스 메모","textarea"),counter=el("small","0 / 300바이트");
    memo.rows=4;
    memo.oninput=()=>{counter.textContent=new TextEncoder().encode(memo.value).length+" / 300바이트";};
    const submit=el("button","기록 등록");
    form.append(counter,submit,localLink("취소","#records"),status);
    let busy=false, revision=0, submission=null;
    function values(){
      return Object.fromEntries(Object.entries(inputs).filter(([,v])=>v.type!=="file").map(([k,v])=>[k,v.value]));
    }
    function invalidate(){
      revision++;
      submission=null;
      const draft=values();
      const hasFields=["name","edition","date","course","bib","net","gun"].some(k=>draft[k]);
      preview.replaceChildren(certificate(certificateUrl||hasFields ? {...draft,certificate:certificateUrl} : null),memoCard(draft.memo));
    }
    invalidate();
    form.addEventListener("input",()=>{invalidate();status.textContent=certificateError;});

    function fieldError(field,message){
      status.textContent=message;
      field.focus();
    }
    // 261207TT002C_FIX06: 변경 전까지 검증된 본문과 티켓을 유지해 응답 유실 후에도 같은 키로 재시도한다.
    form.onsubmit=async e=>{
      e.preventDefault();
      if(busy)return;
      for(const [k,title] of [["name","대회명을"],["date","대회일을"],["course","참가 종목을"],["net","넷타임을"]]){
        if(!inputs[k].value.trim()||!inputs[k].validity.valid)return fieldError(inputs[k],title+" 입력하세요.");
      }
      for(const [k,title] of [["net","넷타임"],["gun","건타임"]]){
        const time=inputs[k].value.trim();
        if(time&&(!/^\d{1,3}:[0-5]\d:[0-5]\d$/.test(time)||!/[1-9]/.test(time)))return fieldError(inputs[k],title+"은 시:분:초 형식의 양수여야 합니다.");
      }
      if(files.files.length>5)return fieldError(files,"사진은 최대 5장입니다.");
      if(loading||certificateError)return fieldError(upload,certificateError||"기록증을 읽는 중입니다. 잠시 후 등록하세요.");
      if(new TextEncoder().encode(memo.value).length>300)return fieldError(memo,"레이스 메모는 UTF-8 300바이트까지 입력할 수 있습니다.");
      const rev=revision;
      busy=true;submit.disabled=true;form.inert=true;
      submit.textContent="등록 중…";status.textContent="입력값과 첨부 파일을 확인하고 있습니다.";
      let failedField=null;
      try{
        if(!submission){
          const data=values();
          failedField=files;
          data.photos=[];
          for(const file of files.files){
            if(file.size>2097152||!["image/jpeg","image/png"].includes(file.type))throw Error("사진은 2MiB 이하 JPEG/PNG를 선택하세요.");
            const url=await readImage(file),image=new Image();
            image.src=url;
            try{await image.decode();}catch{throw Error("선택한 사진을 읽을 수 없습니다.");}
            if(image.naturalWidth*image.naturalHeight>12000000)throw Error("사진은 최대 1200만 화소까지 지원합니다.");
            data.photos.push(url.split(",")[1]);
          }
          failedField=null;
          if(certificateUrl)data.certificate=certificateUrl.split(",")[1];
          if(rev!==revision||!form.isConnected)return;
          const {result}=await api("/api/record-preview",data);
          if(rev!==revision||!form.isConnected)return;
          submission={data,key:result.key,ticket:result.ticket};
        }
        status.textContent="기록을 저장하고 있습니다.";
        const {result:id}=await api("/api/record-save",submission);
        if(rev===revision&&form.isConnected)location.hash="#record/"+id;
      }catch(err){
        if(rev===revision&&form.isConnected)status.textContent=err.message+" 입력을 확인한 뒤 다시 등록할 수 있습니다.";
      }finally{
        busy=false;submit.disabled=false;form.inert=false;submit.textContent="기록 등록";
        if(failedField&&rev===revision)failedField.focus();
      }
    };
    grid.append(form,preview);return grid;
  }
  function day(v) {
    if(typeof v!=="string")return "";
    if(/^\d{4}-\d\d-\d\d$/.test(v))return v;
    return /^\d{4}-\d\d-\d\dT/.test(v)&&Number.isFinite(Date.parse(v))?displayTime(v).slice(0,10):"";
  }
  function dashboard(all,records) {
    const calendar=section("월별 대회 캘린더"),controls=el("div"),days=el("div"),uncertain=new Set();
    const capacity=section("코스별 모집 정원"),states=section("접수 현황"),gear=section("장비 가격"),recent=section("최근 대회기록");
    states.dataset.artwork="shoe";
    const current=el("div"),applied=el("div");
    for(const [title,box,kind] of [["공식 접수 중",current,"official"],["내가 신청한 대회",applied,"applied"]]){
      const group=el("div"); group.className="registration-state "+kind;group.append(el("h3",title),box);states.append(group);
    }
    const [year,m]=month.split("-").map(Number);
    function shift(delta){month=new Date(Date.UTC(year,m-1+delta,1)).toISOString().slice(0,7);renderPage();}
    controls.append(button("‹ 이전 달",()=>shift(-1)),el("strong",month+" · KST"),button("다음 달 ›",()=>shift(1)));controls.className="month-controls";
    calendar.append(controls,days);days.className="month-grid";
    for(const w of "일월화수목금토") days.append(el("b",w));
    for(let i=0;i<new Date(Date.UTC(year,m-1,1)).getUTCDay();i++) days.append(el("div"));
    const cells={};
    for(let i=1;i<=new Date(Date.UTC(year,m,0)).getUTCDate();i++){const cell=el("div");cell.append(el("small",i));cells[month+"-"+String(i).padStart(2,"0")]=cell;days.append(cell);}
    const bars=[];
    for(const t of all){
      let open=false,mine=false;
      const markedDays=new Set();
      const entries=Object.entries(t.confirmed.rows);
      if(!entries.length)uncertain.add(t);
      for(const [course,r] of entries){
        const date=day(r.race?.value||r.event_start?.value);
        if(!date)uncertain.add(t);
        if(cells[date]){
          const event=link(t.name+" "+course,t.guide);event.className="race-day";cells[date].append(event);
          bars.push([t.name+" · "+course,r.capacity?.value]);mine=true;
        }
        const source=t.production.edition===t.confirmed.edition?t.production.confirmed?.find(x=>x.course===course):null;
        const windows=source?.registration_dates?.length?source.registration_dates:[{start:r.start?.value,close:r.close?.value}];
        for(const p of windows){
          const start=day(p.start),end=day(p.close);
          if(p.issue||!start||!end||end<start){uncertain.add(t);continue;}
          for(const [d,cell] of Object.entries(cells)) if(start<=d&&d<=end&&!markedDays.has(d)){
            markedDays.add(d);
            const a=link(t.name+" 접수",t.guide);
            a.className="window";a.title=t.name+" · "+start+" ~ "+end;
            if(d!==start&&!d.endsWith("-01")&&new Date(d+"T00:00:00Z").getUTCDay()!==0)a.classList.add("continuation");
            cell.append(a);
          }
          const now=Date.now();
          if(start<=today()&&today()<=end&&(!p.start.includes("T")||Date.parse(p.start)<=now)&&(!p.close.includes("T")||now<=Date.parse(p.close)))open=true;
        }
      }
      if(open)current.append(link(t.name,t.guide));
      if(mine&&t.applied)applied.append(link(t.name,t.guide));
    }
    for(const box of [current,applied])if(!box.childElementCount)box.append(el("p","해당 대회 없음"));
    if(uncertain.size){calendar.append(el("h3","일정 확인 필요"));for(const t of uncertain)calendar.append(link(t.name,t.guide)," ");}
    const max=Math.max(1,...bars.map(([,v])=>Number(v)||0));
    for(const [label,value] of bars){const row=el("p",label+" · ");if(Number.isInteger(value)&&value>0){const bar=el("progress");bar.max=max;bar.value=value;row.append(bar," "+value+"명");}else row.append("미공개");capacity.append(row);}
    if(!bars.length)capacity.append(el("p","이달에 개최되는 대회가 없습니다."));
    gear.append(el("p","준비 중"));const cards=el("div");cards.className="record-cards recent-track";cards.append(...records.map(card));recent.append(records.length?cards:el("p","등록된 기록이 없습니다."));
    const pair=el("div");pair.className="record-grid";pair.append(capacity,states);root.append(calendar,pair,gear,recent);
  }
  async function renderPage(){
    const token=++generation,route=location.hash;
    if(!(route.startsWith("#record")||["#dashboard","#reviews"].includes(route)))return;
    root.replaceChildren();
    try{
      // 261207TT002C_FIX01: 시안 C의 아이콘을 등록 제목에만 표시한다.
      if(route==="#record-new"){
        const heading=el("h1","대회기록 등록");heading.className="record-entry-title";
        const icon=Object.assign(el("img"),{src:"/approved-002c/icon-record-entry.png",alt:""});
        heading.prepend(icon);root.append(heading,editor());return;
      }
      const [records,all]=await Promise.all([api("/api/records"),api("/api/dashboard-targets")]);if(token!==generation)return;
      if(route==="#dashboard"){dashboard(all,records);return;}
      root.append(el("h1","대회 기록"));
      if(route.startsWith("#record/")){const r=records.find(x=>x.id===route.slice(8));root.append(localLink("목록","#records"),r?detail(r):el("p","기록을 찾을 수 없습니다."));return;}
      root.append(localLink("기록 등록","#record-new"));const list=el("div");list.className="record-cards";list.append(...records.map(card));root.append(records.length?list:el("p","등록된 기록이 없습니다."));
    }catch(err){if(token===generation)root.textContent=err.message;}
  }
  addEventListener("hashchange",renderPage);renderPage();
})();

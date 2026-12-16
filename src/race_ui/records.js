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
  const localLink = (label,hash,className="") => Object.assign(el("a",label),{href:hash,className});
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
  function detail(r, {editPreview = false} = {}) {
    const grid=el("div"), side=el("div"); grid.className="record-grid record-detail";
    const frame=el("div");frame.className="detail-certificate";frame.append(certificate(r));
    // 261212TT001U_FIX01 같은 기록의 기본 템플릿으로 PC 업로드 기록증의 표시 한계를 정한다.
    if (r.certificate) {
      const sizingTemplate = certificate({...r, certificate:null});
      sizingTemplate.classList.add("certificate-size-reference");
      sizingTemplate.inert = true;
      sizingTemplate.setAttribute("aria-hidden", "true");
      frame.append(sizingTemplate);
      // 261212TT001U_FIX03 카드 높이와 독립적으로 같은 기록의 FIX02 템플릿 높이에서 확대 한도를 구한다.
      const originalLink = frame.querySelector(".uploaded-certificate a");
      const observer = new ResizeObserver(() => {
        const height = sizingTemplate.getBoundingClientRect().height;
        if (!height) return;
        let limit = height * 1.3;
        // 사진 없이 짧은 메모만 있으면 양쪽의 자연 높이를 유지한다.
        if (side.firstElementChild) {
          const top = side.firstElementChild.getBoundingClientRect().top;
          const bottom = side.lastElementChild.getBoundingClientRect().bottom;
          const style = getComputedStyle(frame);
          const upload = frame.firstElementChild;
          const available = bottom - top - ["paddingTop","paddingBottom","borderTopWidth","borderBottomWidth"]
            .reduce((sum, key) => sum + parseFloat(style[key]), 0);
          const inner = getComputedStyle(upload);
          const linkHeight = originalLink ? originalLink.getBoundingClientRect().height + parseFloat(inner.rowGap) : 0;
          // 261212TT001U_FIX04 사진·메모 패널의 실제 안쪽 높이까지 큰 기록증을 표시한다.
          const usable = available - parseFloat(inner.marginTop) - parseFloat(inner.marginBottom) - linkHeight;
          if (editPreview) {
            if (r.photos.length) limit = Math.min(limit, usable);
          } else {
            limit = r.photos.length ? usable : Math.max(limit, usable);
          }
        }
        frame.style.setProperty("--upload-limit", Math.max(0, limit) + "px");
      });
      observer.observe(sizingTemplate);
      observer.observe(side);
      if (originalLink) observer.observe(originalLink);
    }
    grid.append(frame,side);
    if(r.photos.length) {
      const box=section("대회 사진"), hero=el("img"); box.classList.add("detail-photos");hero.src=r.photos[0];hero.alt="대회 사진 1";hero.className="record-hero";
      const photoFrame=el("div");photoFrame.className="detail-photo-frame";photoFrame.append(hero);box.append(photoFrame);
      if(r.photos.length>1)r.photos.forEach((src,i)=>{const b=button("사진 "+(i+1),()=>{hero.src=src;hero.alt=b.ariaLabel;});b.ariaLabel="사진 "+(i+1);const img=el("img");img.src=src;img.alt="";b.replaceChildren(img);b.className="thumb";box.append(b);});
      side.append(box);
    }
    if(r.memo)side.append(memoCard(r.memo));
    return grid;
  }
  // 261212TT001U_FIX04 PC 날짜 선택은 읽기 전용 버튼과 키보드 달력을 사용하고 네이티브 날짜 값을 공유한다.
  function desktopCalendar(input, box) {
    const trigger = button("", open), dialog = el("dialog"), days = el("div");
    const heading = el("strong"), navigation = el("div");
    const iso = date => [date.getFullYear(), String(date.getMonth()+1).padStart(2,"0"),
      String(date.getDate()).padStart(2,"0")].join("-");
    let cursor;
    trigger.className = "calendar-trigger";
    trigger.setAttribute("aria-haspopup", "dialog");
    const sync = () => {
      trigger.textContent = input.value || "YYYY-MM-DD";
      trigger.setAttribute("aria-label", "대회일 " + (input.value || "선택"));
    };
    function render() {
      const year = cursor.getFullYear(), month = cursor.getMonth();
      heading.textContent = year + "년 " + (month+1) + "월";
      days.replaceChildren();
      for (const weekday of "일월화수목금토") days.append(el("span", weekday));
      const last = new Date(year, month+1, 0).getDate();
      for (let n=1; n<=last; n++) {
        const value = iso(new Date(year, month, n));
        const day = button(String(n), () => {
          input.value = value;
          input.dispatchEvent(new Event("input", {bubbles:true}));
          dialog.close();
        });
        day.setAttribute("aria-label", value);
        day.setAttribute("aria-pressed", String(value === input.value));
        if (n === 1) day.style.gridColumnStart = new Date(year, month, 1).getDay()+1;
        day.tabIndex = n === cursor.getDate() ? 0 : -1;
        days.append(day);
      }
    }
    function open() {
      cursor = new Date((input.value || today())+"T12:00:00");
      render();
      dialog.showModal();
      days.querySelector("[tabindex='0']").focus();
    }
    function moveMonth(delta) {
      cursor = new Date(cursor.getFullYear(), cursor.getMonth()+delta, 1);
      render();
    }
    days.onkeydown = event => {
      const shift = {ArrowLeft:-1, ArrowRight:1, ArrowUp:-7, ArrowDown:7}[event.key];
      if (!shift) return;
      event.preventDefault();
      cursor.setDate(cursor.getDate()+shift);
      render();
      days.querySelector("[tabindex='0']").focus();
    };
    dialog.className = "record-calendar";
    dialog.setAttribute("aria-label", "대회일 선택");
    navigation.append(button("이전 해", () => moveMonth(-12)), button("이전 달", () => moveMonth(-1)), heading,
      button("다음 달", () => moveMonth(1)), button("다음 해", () => moveMonth(12)));
    dialog.append(navigation, days, button("닫기", () => dialog.close()));
    dialog.onclose = () => trigger.focus();
    box.append(trigger);
    box.closest("form").append(dialog);
    input.addEventListener("input", sync);
    sync();
    return trigger;
  }
  function editor(original=null) {
    const grid=el("div"),form=el("form"),preview=el("div"),status=el("p");
    // 261207TT003U_FIX02: 등록과 수정의 네이티브 입력에 같은 폼 스타일을 적용한다.
    grid.className="record-grid";form.className="panel record-editor";status.setAttribute("role","status");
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
    // 261207TT003U_FIX03: 날짜 외곽은 폼이 정하고 네이티브 달력에서만 값을 선택한다.
    const dateInput=inputs.date, dateBox=el("span");
    dateBox.className="record-date-box";
    dateInput.replaceWith(dateBox);dateBox.append(dateInput);
    dateInput.addEventListener("click",()=>{
      try{dateInput.showPicker?.();}catch{/* Native click remains available. */}
    });
    dateInput.addEventListener("keydown",event=>{
      if(event.ctrlKey || event.metaKey)return;
      if(event.key==="Enter" || event.key===" "){
        if(dateInput.showPicker){
          try{dateInput.showPicker();event.preventDefault();}catch{/* Use native activation. */}
        }
      }else if(!event.altKey && (/^[0-9a-z]$/i.test(event.key) ||
          ["ArrowUp","ArrowDown","Backspace","Delete"].includes(event.key))){
        event.preventDefault();
      }
    });
    for(const event of ["paste","drop"])dateInput.addEventListener(event,e=>e.preventDefault());
    for(const k of ["name","date","course","net"]) inputs[k].required=true;
    const files=field("upload","사진 선택 (최대 5장)","file");files.accept="image/jpeg,image/png";files.multiple=true;
    // 261207TT002C_FIX04: 기록증 한 장은 사진 모음과 별도로 선택·교체·제거한다.
    const upload=field("certificate","기록증 업로드 (선택)","file");
    upload.accept="image/jpeg,image/png";
    let certificateUrl=original?.certificate || "", certificateError="", loading=false;
    let certificateChanged=false, keepPhotos=(original?.photos || []).map((_,i)=>i);
    const retained=el("div"), selected=el("div");
    let photoSelection=0, convertedPhotos=Promise.resolve([]);
    files.onchange=()=>{
      const selection=++photoSelection;
      selected.replaceChildren();
      const chosen=Array.from(files.files);
      convertedPhotos=(async()=>{
        if(chosen.length>5)throw Error("사진은 최대 5장입니다.");
        const urls=[];
        for(const file of chosen){
          let url;
          try{url=await readPhoto(file);}
          catch(error){throw Error("사진 "+(urls.length+1)+" ("+file.name+"): "+error.message);}
          if(selection!==photoSelection)return [];
          urls.push(url);
          selected.append(Object.assign(el("img"),{src:url,width:72,alt:"선택한 사진 "+urls.length}));
        }
        return urls;
      })();
      convertedPhotos.catch(error=>{if(selection===photoSelection)status.textContent=error.message;});
    };
    function showRetained(){
      retained.replaceChildren();
      for(const i of keepPhotos){
        const thumb=Object.assign(el("img"),{src:original.photos[i],alt:"기존 사진 "+(i+1),width:72});
        retained.append(thumb,button("사진 "+(i+1)+" 제거",()=>{
          keepPhotos=keepPhotos.filter(position=>position!==i);
          showRetained();invalidate();
        }));
      }
    }
    showRetained();form.append(retained,selected);
    const remove=button("기록증 제거",()=>{
      upload.value="";certificateUrl="";certificateError="";loading=false;
      certificateChanged=true;remove.hidden=true;status.textContent="";invalidate();
    });
    remove.hidden=!certificateUrl;form.append(remove);
    // 261207TT003U_FIX01: iOS 디코더의 표시 치수와 별개로 실제 JPEG/PNG 헤더 및 전송 바이트를 검사한다.
    function imageHeader(url){
      const raw=atob(url.slice(url.indexOf(",")+1));
      const byte=i=>raw.charCodeAt(i);
      const word=i=>byte(i)*256+byte(i+1);
      const uint32=i=>word(i)*65536+word(i+2);
      let width=0,height=0,multiPicture=false;
      if(raw.startsWith("\x89PNG\r\n\x1a\n") && raw.length>=33 &&
         uint32(8)===13 && raw.slice(12,16)==="IHDR"){
        width=uint32(16);height=uint32(20);
      }else if(word(0)===0xffd8){
        let i=2;
        while(i<raw.length && byte(i)===255){
          while(byte(i)===255)i++;
          const marker=byte(i++);
          if(marker===0xda || marker===0xd9)break;
          const length=word(i);
          if(!(length>=2 && i+length<=raw.length))break;
          if(marker===0xe2 && raw.slice(i+2,i+6)==="MPF\x00")multiPicture=true;
          if([0xc0,0xc1,0xc2,0xc3,0xc5,0xc6,0xc7,0xc9,0xca,0xcb,0xcd,0xce,0xcf].includes(marker)){
            if(length>=8){height=word(i+3);width=word(i+5);}
          }
          i+=length;
        }
      }
      if(!width || !height)throw Error("이미지 파일의 크기를 확인할 수 없습니다.");
      return {width,height,bytes:raw.length,multiPicture};
    }
    // 261207TT003U_FIX03: 일반 사진은 선택기가 전달한 바이트로 형식을 판별하고 MPO는 단일 JPEG로 그린다.
    async function readPhoto(file){
      const header=new Uint8Array(await file.slice(0,8).arrayBuffer());
      const jpeg=header[0]===255 && header[1]===216;
      const png=[137,80,78,71,13,10,26,10].every((b,i)=>header[i]===b);
      if(!jpeg && !png){
        if(/\.(dng|raw|nef|cr[23]|arw|raf|rw2|orf)$/i.test(file.name) ||
           /raw|dng/i.test(file.type))
          throw Error("RAW 사진은 지원하지 않습니다. JPEG로 변환한 뒤 다시 선택하세요.");
        throw Error("미지원 형식입니다. RAW 사진은 JPEG로 변환한 뒤 다시 선택하세요. JPEG와 PNG를 지원합니다.");
      }
      return readImage(file.slice(0,file.size,jpeg?"image/jpeg":"image/png"),true);
    }
    async function readImage(file, photo=false){
      if(!["image/jpeg","image/png"].includes(file.type))throw Error("JPEG 또는 PNG 이미지를 선택하세요.");
      const url=await new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(reader.result);
        reader.onerror=()=>reject(Error("이미지를 읽을 수 없습니다."));
        reader.readAsDataURL(file);
      });
      const source=imageHeader(url);
      if(source.bytes!==file.size)throw Error("이미지 파일을 다시 선택하세요.");
      const img=new Image();img.src=url;
      try{await img.decode();}catch{throw Error("선택한 사진을 읽을 수 없습니다.");}
      let {width,height}=source;
      // The decoded image already includes EXIF rotation, including on canvas.
      if((width>height)!==(img.naturalWidth>img.naturalHeight))[width,height]=[height,width];
      const pixels=width*height;
      if(pixels<=12000000 && file.size<=2097152 && !(photo && source.multiPicture))return url;
      const canvas=document.createElement("canvas");
      let scale=Math.min(1,Math.sqrt(12000000/pixels));
      while(scale*Math.max(width,height)>=1){
        canvas.width=Math.max(1,Math.floor(width*scale));
        canvas.height=Math.max(1,Math.floor(height*scale));
        const ctx=canvas.getContext("2d");
        ctx.fillStyle="white";ctx.fillRect(0,0,canvas.width,canvas.height);
        ctx.drawImage(img,0,0,canvas.width,canvas.height);
        for(const quality of [0.94,0.85,0.75]){
          const output=canvas.toDataURL("image/jpeg",quality);
          if(!output.startsWith("data:image/jpeg;base64,"))throw Error("이미지를 변환할 수 없습니다.");
          const encoded=imageHeader(output);
          if(encoded.width!==canvas.width || encoded.height!==canvas.height ||
             encoded.width*encoded.height>12000000)throw Error("변환된 이미지 크기를 확인하세요.");
          if(encoded.bytes<=2097152)return output;
        }
        scale*=0.8;
      }
      throw Error("이미지를 변환할 수 없습니다.");
    }
    async function updateCertificate(){
      const file=upload.files[0];
      certificateError="";loading=Boolean(file);remove.hidden=!file&&!certificateUrl;
      invalidate();status.textContent="";
      if(!file)return;
      try{
        const url=await readImage(file);
        if(upload.files[0]===file){certificateUrl=url;certificateChanged=true;}
      }catch(error){
        if(upload.files[0]!==file)return;
        certificateError="기록증을 확인하세요. "+error.message;status.textContent=certificateError;upload.focus();
      }finally{
        if(upload.files[0]===file){loading=false;invalidate();}
      }
    }
    upload.onchange=updateCertificate;
    const memo=field("memo","레이스 메모","textarea"),counter=el("small","0 / 300바이트");
    memo.rows=4;
    memo.oninput=()=>{counter.textContent=new TextEncoder().encode(memo.value).length+" / 300바이트";};
    if(original){
      for(const [key,input] of Object.entries(inputs))if(input.type!=="file")input.value=original[key] || "";
      memo.oninput();
    }
    // 261212TT001U_FIX04: 마우스를 연결한 터치 기기에서도 기본 달력을 유지한다.
    if (navigator.maxTouchPoints === 0) dateBox.classList.add("desktop-calendar-capable");
    const dateTrigger = desktopCalendar(dateInput, dateBox);
    if (!original) preview.className = "new-record-preview";
    const submit=el("button",original?"미리보기":"기록 등록");
    // 261207TT003U_FIX02: 등록·수정의 취소 링크는 동일한 보조 버튼을 사용한다.
    form.append(counter,submit,localLink("취소",original?"#record/"+original.id:"#records","record-action outline"),status);
    let busy=false, revision=0, submission=null;
    function values(){
      return Object.fromEntries(Object.entries(inputs).filter(([,v])=>v.type!=="file").map(([k,v])=>[k,v.value]));
    }
    function invalidate(){
      revision++;
      submission=null;
      if(original)submit.textContent="미리보기";
      const draft=values();
      const hasFields=["name","edition","date","course","bib","net","gun"].some(k=>draft[k]);
      preview.replaceChildren(certificate(certificateUrl||hasFields ? {...draft,certificate:certificateUrl} : null),memoCard(draft.memo));
    }
    invalidate();
    form.addEventListener("input",()=>{invalidate();status.textContent=certificateError;});

    function fieldError(field,message){
      status.textContent=message;
      (field === dateInput && dateTrigger.offsetWidth ? dateTrigger : field).focus();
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
      if(files.files.length+keepPhotos.length>5)return fieldError(files,"사진은 최대 5장입니다.");
      if(loading||certificateError)return fieldError(upload,certificateError||"기록증을 읽는 중입니다. 잠시 후 등록하세요.");
      if(new TextEncoder().encode(memo.value).length>300)return fieldError(memo,"레이스 메모는 UTF-8 300바이트까지 입력할 수 있습니다.");
      const rev=revision;
      busy=true;submit.disabled=true;form.inert=true;
      submit.textContent=original?"확인 중…":"등록 중…";status.textContent="입력값과 첨부 파일을 확인하고 있습니다.";
      let failedField=null;
      try{
        if(!submission){
          const data=values();
          failedField=files;
          const urls=await convertedPhotos;
          if(rev!==revision||!form.isConnected)return;
          data.photos=urls.map(url=>url.split(",")[1]);
          if(original){
            data.url=original.url;
            if(certificateChanged)data.certificate=certificateUrl?certificateUrl.split(",")[1]:null;
            submission={id:original.id,revision:original.revision,keepPhotos:[...keepPhotos],data};
            preview.replaceChildren(detail({...data,certificate:certificateUrl,photos:[
              ...keepPhotos.map(i=>original.photos[i]),...urls
            ]}, {editPreview:true}));
            status.textContent="미리보기를 확인하고 변경사항을 저장하세요.";
            return;
          }
          failedField=null;
          if(certificateUrl)data.certificate=certificateUrl.split(",")[1];
          if(rev!==revision||!form.isConnected)return;
          const {result}=await api("/api/record-preview",data);
          if(rev!==revision||!form.isConnected)return;
          submission={data,key:result.key,ticket:result.ticket};
        }
        status.textContent="기록을 저장하고 있습니다.";
        const {result:id}=await api(original?"/api/record-update":"/api/record-save",submission);
        if(rev===revision&&form.isConnected)location.hash="#record/"+id;
      }catch(err){
        if(rev===revision&&form.isConnected)status.textContent=original?err.message:err.message+" 입력을 확인한 뒤 다시 등록할 수 있습니다.";
      }finally{
        busy=false;submit.disabled=false;form.inert=false;submit.textContent=original?(submission?"변경사항 저장":"미리보기"):"기록 등록";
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
        // 261208TT001U_FIX02: 명시적으로 수동 저장한 날짜형 기간도 접수 현황에 반영한다.
        const windows=r.registration_dates?.value || (source?.registration_dates?.length?source.registration_dates:[{start:r.start?.value,close:r.close?.value}]);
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
      if(open && !t.past)current.append(link(t.name,t.guide));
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
  const savedViews=new Map();
  let visibleRoute;
  async function renderPage(){
    const token=++generation,route=location.hash;
    if(!(route.startsWith("#record")||["#dashboard","#reviews"].includes(route))){visibleRoute=null;return;}
    if(route!==visibleRoute){
      root.replaceChildren(...(savedViews.get(route)||[]));
      visibleRoute=route;
    }
    root.querySelector(".refresh-error")?.remove();
    try{
      // 261207TT002C_FIX01: 시안 C의 아이콘을 등록 제목에만 표시한다.
      if(route==="#record-new"){
        const heading=el("h1","대회기록 등록");heading.className="record-entry-title";
        const icon=Object.assign(el("img"),{src:"/approved-002c/icon-record-entry.png",alt:""});
        heading.prepend(icon);root.append(heading,editor());return;
      }
      const [records,all]=await Promise.all([api("/api/records"),route==="#dashboard"?api("/api/dashboard-targets"):null]);
      if(token!==generation || route!==location.hash)return;
      root.replaceChildren();
      if(route==="#dashboard"){dashboard(all,records);savedViews.set(route,[...root.children]);return;}
      const heading=el("h1","대회 기록");root.append(heading);
      if(route.startsWith("#record/")||route.startsWith("#record-edit/")){
        const r=records.find(x=>x.id===route.split("/")[1]);
        if(!r){root.append(el("p","기록을 찾을 수 없습니다."));return;}
        // 261207TT003U_FIX02: 상세와 수정의 목록 링크는 등록 취소와 같은 보조 버튼이다.
        root.append(localLink("목록","#records","record-action outline"));
        if(route.startsWith("#record-edit/")){heading.textContent="기록 수정";root.append(editor(r));return;}
        const status=el("p"),remove=button("기록 삭제",async()=>{
          if(!confirm(r.name+" ("+r.date+") 기록을 삭제할까요?"))return;
          remove.disabled=true;
          try{await api("/api/record-delete",{id:r.id,revision:r.revision});location.hash="#records";}
          catch(err){status.textContent=err.message;remove.disabled=false;}
        });
        status.setAttribute("role","status");
        // 261207TT003U_FIX02: 상세의 주·보조 동작을 한 줄에서 정렬하고 각 컨트롤의 의미를 유지한다.
        const actions=el("div");actions.className="record-detail-actions";
        remove.className="record-action outline";
        actions.append(localLink("기록 수정","#record-edit/"+r.id,"record-action"),remove);
        root.append(detail(r),actions,status);return;
      }
      const bar=el("div"),actions=el("nav");
      bar.className="record-list-heading";heading.replaceWith(bar);bar.append(heading,actions);
      const listLink=localLink("목록","#records");listLink.setAttribute("aria-current","page");
      actions.append(localLink("＋ 기록 등록","#record-new"),listLink);
      const list=el("div");list.className="record-cards";list.append(...records.map(card));root.append(records.length?list:el("p","등록된 기록이 없습니다."));
      savedViews.set(route,[...root.children]);
    }catch(err){
      if(token!==generation || route!==location.hash)return;
      const error=el("p","재조회 실패 · "+err.message);
      error.className="refresh-error";error.setAttribute("role","alert");root.prepend(error);
    }
  }
  addEventListener("menu-refresh",renderPage);addEventListener("hashchange",renderPage);renderPage();
})();

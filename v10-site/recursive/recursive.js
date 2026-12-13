"use strict";
(() => {
  const state = {data:null,stage:"f2",measure:"nominal",focal:"USA",objective:"gdp",caseId:null};
  const countries = {USA:"США",CHN:"Китай",DEU:"Германия",JPN:"Япония",IND:"Индия",RUS:"Россия"};
  const goals = {gdp:"Средний ВВП",race:"Зачёт первого достижения порога",p5:"Нижний 5%-квантиль ВВП",catastrophe:"Минимум катастроф"};
  const colors = {D:"#2563eb",T:"#b76c15",H:"#7c3aed",mixed:"#0f766e"};
  const selectedEntries = goal => ["D","T","H","mixed"].filter(family=>goal.selected[family]).map(family=>[family,goal.selected[family]]);
  const $ = id => document.getElementById(id);
  const el = (tag,text,className) => {const node=document.createElement(tag);if(text!==undefined&&text!==null)node.textContent=String(text);if(className)node.className=className;return node;};
  const num = (value,digits=2) => Number.isFinite(value)?new Intl.NumberFormat("ru-RU",{maximumFractionDigits:digits,minimumFractionDigits:digits}).format(value):"—";
  const percent = value => Number.isFinite(value)?num(value*100,2)+"%":"—";
  const assetVersion = document.querySelector('meta[name="publication-version"]')?.content||"unversioned";
  const assetURL = url => url+(url.includes("?")?"&":"?")+"v="+encodeURIComponent(assetVersion);
  const value = (summary,objective) => summary[{gdp:"gdp_mean",race:"race_mean",p5:"gdp_p5",catastrophe:"catastrophe_mean"}[objective]];
  const formatted = (v,objective) => objective==="race"||objective==="catastrophe"?percent(v):num(v,2);
  const delta = (v,objective) => objective==="race"||objective==="catastrophe"?num(v*100,3)+" п.п.":num(v,3);
  const link = (text,url,className) => {const node=el("a",text,className);node.href=url.startsWith("data/")?assetURL(url):url;return node;};
  const badge = (text,kind) => el("span",text,"badge"+(kind?" "+kind:""));
  const table = (heads,rows,className) => {
    const shell=el("div",null,"table-shell");shell.tabIndex=0;
    const t=el("table",null,className),thead=el("thead"),tr=el("tr");
    heads.forEach(h=>tr.append(el("th",h)));thead.append(tr);t.append(thead);
    const tbody=el("tbody");
    rows.forEach(row=>{const r=el("tr");row.forEach((v,i)=>{const cell=el("td");if(v instanceof Node)cell.append(v);else cell.textContent=v===undefined||v===null?"—":String(v);r.append(cell);});tbody.append(r);});
    t.append(tbody);shell.append(t);return shell;
  };
  function option(select,id,label,selected){const o=el("option",label);o.value=id;o.selected=selected;select.append(o);}
  function matching(){return state.data.cases.filter(c=>c.stage===state.stage&&c.case.gdp_measure===state.measure&&c.case.focal===state.focal);}
  function selectionFromURL(){
    const params=new URLSearchParams(location.search);
    if(["f2","f3","f4"].includes(params.get("stage")))state.stage=params.get("stage");
    if(["nominal","ppp"].includes(params.get("gdp")))state.measure=params.get("gdp");
    if(countries[params.get("focal")])state.focal=params.get("focal");
    if(goals[params.get("objective")])state.objective=params.get("objective");
    state.caseId=params.get("case");
  }
  function remember(){
    const query=new URLSearchParams({stage:state.stage,gdp:state.measure,focal:state.focal,objective:state.objective});
    if(state.caseId)query.set("case",state.caseId);
    history.replaceState(null,"",location.pathname+"?"+query.toString());
  }
  function coverage(){
    const root=$("coverage");root.replaceChildren();
    ["f2","f3","f4"].forEach(stage=>{
      const record=state.data.coverage.stages[stage],card=el("div",null,"coverage-card");
      card.append(el("small",stage.toUpperCase()+" · "+state.data.labels.stages[stage]),el("div",record.completed+" / "+record.planned,"big"),el("small",record.full?"Все запланированные сценарии завершены":"Завершённые / запланированные"));
      const p=el("div",null,"progress"),bar=el("span");bar.style.width=(record.planned?100*record.completed/record.planned:0)+"%";p.append(bar);card.append(p);root.append(card);
    });
    const status=$("load-status"),c=state.data.coverage;
    status.textContent=c.completed===c.planned&&c.planned>0?"Опубликован полный охват зафиксированного плана. Численная неопределённость результатов сохраняется в каждом сравнении.":"Промежуточный охват: "+c.completed+" из "+c.planned+" пар «этап × сценарий». Числа из незавершённых расчётов не показаны.";
    status.textContent+=" Уникальных сценариев в плане: "+c.unique_cases_planned+"; все предусмотренные этапы завершены для "+c.unique_cases_all_stages_completed+".";
    const warning=$("f1-warning"),f=state.data.f1_limitations;
    warning.hidden=false;warning.replaceChildren();
    if(f.strict_point_sign_changes){
      warning.append(el("strong","F1: точечные сравнения чувствительны к численной точности."),document.createTextNode(" В завершённых измерениях обнаружено "+f.strict_point_sign_changes+" смен знака контраста «профили × цель × уточнение». Это описательный счёт, не тест значимости. Малые эталоны относятся только к малым сценариям и не устанавливают победителя эмпирической игры. "));
    }else{
      warning.classList.remove("notice-danger");warning.append(document.createTextNode(f.numerical_cases?"В переданных F1-выборках строгая смена знака точечного контраста не обнаружена. Это не сертификат точности большой игры. ":"Завершённое и хешированное свидетельство F1 пока не включено. Численная точность большой игры этой сборкой не подтверждается. "));
    }
    warning.append(document.createTextNode("Допуск к описательной серии не означает, что все проверки точности пройдены. "),link("Области измерений и интервалы ↓","#f1-title"));
  }
  function refreshFilters(){
    $("measure").value=state.measure;$("objective").value=state.objective;
    const focal=$("focal");focal.replaceChildren();
    Object.entries(countries).forEach(([id,label])=>option(focal,id,label,state.focal===id));
    const scenarios=matching();
    if(!scenarios.some(c=>c.id===state.caseId)){
      const preferred=scenarios.find(c=>c.status==="completed")||scenarios[0];state.caseId=preferred?preferred.id:null;
    }
    const structure=$("structure");structure.replaceChildren();
    scenarios.forEach(c=>option(structure,c.id,(c.status==="completed"?"":"⏳ ")+c.label,state.caseId===c.id));
    if(!scenarios.length)option(structure,"","Нет сценариев в этом разделе",true);
    structure.disabled=!scenarios.length;
    document.querySelectorAll("[data-stage]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.stage===state.stage)));
    renderCase();remember();
  }
  function ruleDescription(rule){
    return rule.family+rule.id+": s="+rule.s+"; purge="+Number(rule.purge)+"; r="+rule.r+"; te="+rule.te+"; se="+rule.se+"; tau="+rule.tau+"; "+rule.trigger;
  }
  function observables(caseData,goal){
    const root=el("details",null,"observables");root.append(el("summary","Годовые траектории, Lag80 и D4"));
    const content=el("div",null,"observables-content"),heading=el("div",null,"observable-title"),select=el("select",null,"profile-switch");
    select.setAttribute("aria-label","Политика для годовых рядов и эпизодов");
    selectedEntries(goal).forEach(([family,id])=>option(select,id,(family==="mixed"?"Смешанное":family)+" · "+caseData.profiles[id].class_sequence+" · "+id,false));
    heading.append(el("h3","Наблюдаемые фокальной страны"),select);content.append(heading);
    content.append(el("p","Описательные средние по полным траекториям. Интервалы для этих показателей не вычислены. Эпизоды внутри одной траектории зависимы; при оценке неопределённости нужно пересэмплировать траектории целиком.","section-note"));
    const body=el("div");content.append(body);root.append(content);
    const draw=()=>{
      body.replaceChildren();const profile=caseData.profiles[select.value],obs=profile?.observables;
      if(!obs){body.append(el("p","В этом сохранённом профиле набор course-r-v1 отсутствует. Пропущенные ряды и эпизоды не заменены нулями.","notice"));return;}
      const c=obs.focal_course,grid=el("div",null,"course-summary");
      [[c.lag80_events+" / "+c.lag80_censored,"Lag80: события / цензурирования"],
       [num(c.lag80_completed_event_mean_years,2),"Средний завершённый лаг, лет; только наблюдённые события"],
       [percent(c.d4_pooled_success_fraction),"D4: "+c.d4_success+" успешных из "+c.d4_eligible+" подходящих эпизодов"]].forEach(([v,label])=>{const box=el("div",null,"mini-stat");box.append(el("strong",v),el("small",label));grid.append(box);});
      body.append(grid);
      body.append(el("p","Lag80 исключает начальный курс. Недостижение готовности 0,8 до смены курса или конца горизонта — правое цензурирование. Среднее только завершённых лагов не является средним временем всех поворотов.","table-note"));
      body.append(el("p","D4 требует положительного финансируемого исполнения во всех первых четырёх годах курса длиной ≥4 лет. Начальный курс может учитываться. Коротких цензурированных эпизодов: "+c.d4_censored+". При отсутствии подходящих эпизодов доля не определена.","table-note"));
      if(profile.observables_chart){
        const figure=el("figure",null,"chart-card"),picture=el("picture"),source=el("source"),img=el("img");
        source.media="(max-width: 580px)";source.srcset=assetURL(profile.observables_chart_mobile);img.src=assetURL(profile.observables_chart);img.loading="lazy";
        img.alt="Годовые средние R по уровням, готовности, ВВП и исполнения для "+profile.class_sequence;
        picture.append(source,img);const caption=el("figcaption","R измеряется в конце года после изменения власти и укоренённости; готовность — после финансирования, до изменения власти. Мировой R показан отдельно, когда мировой узел присутствует. Порог на среднем ряде не определяет индивидуальные события Lag80. ");caption.append(link("SVG ↗",profile.observables_chart));figure.append(picture,caption);body.append(figure);
      }else body.append(el("p","Подробные годовые ряды в сохранённой выборке отсутствуют; средние не восстановлены из итоговых счётчиков.","notice"));
      body.append(table(["Страна","События Lag80","Цензурирования","Средний завершённый лаг","D4: успех / подходящие","Доля D4 по эпизодам","Средняя доля D4 по траекториям"],obs.countries.map(row=>[countries[row.country],row.lag80_events,row.lag80_censored,num(row.lag80_completed_event_mean_years,2),row.d4_success+" / "+row.d4_eligible,percent(row.d4_pooled_success_fraction),percent(row.d4_path_mean_success_fraction)])));
      if(obs.annual_trace_paths){
        const events=obs.focal_lag80_events_by_duration||{},censors=obs.focal_lag80_censors_by_duration||{};
        const detail=el("details",null,"duration-detail");detail.append(el("summary","Распределение длительностей Lag80: события и цензурирования отдельно"));
        const bins=[...new Set([...Object.keys(events),...Object.keys(censors)])].sort((a,b)=>Number(a)-Number(b));
        if(bins.length)detail.append(table(["Наблюдаемая длительность, лет","События","Правые цензурирования"],bins.map(k=>[k,events[k]||0,censors[k]||0])));
        else detail.append(el("p","Подходящих поворотов в этой сохранённой выборке нет.","table-note"));
        detail.append(el("p","Цензурированная длительность — время наблюдения без события. Она не прибавляется к завершённым лагам. Это описательные счётчики, без предположения независимости эпизодов.","table-note"));body.append(detail);
      }
      const links=el("p",null,"table-note");links.append(link("Годовые CSV ↗","data/annual_trajectories.csv"),document.createTextNode(" · "),link("Все знаменатели CSV ↗","data/course_metrics.csv"),document.createTextNode(" · "),link("Длительности CSV ↗","data/lag80_durations.csv"));body.append(links);
    };
    select.addEventListener("change",draw);draw();return root;
  }
  function profileCard(family,profile,objective){
    const card=el("article",null,"profile-card");card.style.setProperty("--profile-color",colors[family]);
    card.append(el("div",family==="mixed"?"Смешанное · "+profile.class_sequence:family+" · "+profile.class_sequence,"family"),el("div",formatted(value(profile,objective),objective),"value"));
    card.append(el("div",(objective==="gdp"||objective==="p5"?"млрд, общая шкала · ":"")+profile.n+" траекторий","sub"));
    const details=el("details"),summary=el("summary","Правила "+profile.rule_ids.join(" / ")),list=el("ol",null,"rule-vector");
    profile.rules.forEach(rule=>list.append(el("li",ruleDescription(rule))));details.append(summary,list);card.append(details);return card;
  }
  function comparisons(caseData,goal){
    const title=el("div",null,"table-title");title.append(el("h3","Что отличают парные сравнения"),link("Все интервалы CSV ↗","data/comparisons.csv","text-link"));
    const rows=goal.comparisons.map(row=>{
      const name=row.class_comparison||(caseData.profiles[row.a].class_sequence+" − "+caseData.profiles[row.b].class_sequence);
      const allowance=row.approximation_allowance||{},scope=allowance.scope==="same_target"?"Это измеренное уточнение":"Область ошибки неполна";
      const error=el("div");error.append(el("div",Number.isFinite(allowance.absolute_error)?delta(allowance.absolute_error,state.objective):"Не ограничена"),el("div",scope,"tiny muted"));
      const conclusion=el("div");conclusion.append(el("div",row.verdict_label));
      if(row.tail_exploratory)conclusion.append(el("div","P5: мало наблюдений в хвосте","tiny muted"));
      if(row.bootstrap_resolution_insufficient)conclusion.append(el("div","P5: недостаточно повторов bootstrap","tiny muted"));
      return [name,delta(row.difference,state.objective),"["+delta(row.lower,state.objective)+"; "+delta(row.upper,state.objective)+"]",error,conclusion];
    });
    const fragment=document.createDocumentFragment();fragment.append(title,table(["Сравнение","Разность","Скорректированный интервал","Верхняя ошибка уточнения","Вывод"],rows,"comparison-table"));
    fragment.append(el("p","Положительная разность означает выигрыш первого кандидата. Для катастрофы: риск второго минус риск первого. Верхняя ошибка относится к конечному уточнению, а не к точному решению всей большой игры.","table-note"));
    return fragment;
  }
  function countryTable(caseData,goal){
    const holder=el("section"),title=el("div",null,"table-title"),select=el("select",null,"profile-switch");select.setAttribute("aria-label","Политика для сравнения исходов стран");
    selectedEntries(goal).forEach(([family,id])=>option(select,id,(family==="mixed"?"Смешанное":family)+" · "+caseData.profiles[id].class_sequence+" / "+caseData.profiles[id].rule_ids.join("-"),false));
    title.append(el("h3","Остальные страны в той же гонке"),select);holder.append(title,el("p","Точечные оценки общей мировой игры. Выбор оптимизировал страну в фокусе; это не отдельные оптимумы остальных стран.","table-note"));
    const content=el("div");holder.append(content);
    function update(){
      const profile=caseData.profiles[select.value],rows=profile.country_outcomes.map(c=>[countries[c.country]+(c.country===caseData.case.focal?" · фокус":""),num(c.gdp_mean,2),num(c.gdp_p5,2),percent(c.race_mean),percent(c.catastrophe_mean),num(c.W_mean,3)]);
      content.replaceChildren(table(["Страна","Средний ВВП","P5 ВВП","Первой к порогу","Катастрофа","W"],rows));
      if(profile.world_race){const r=profile.world_race;content.append(el("p","Другие экономики получают "+percent(r.other_economies_credit_mean)+" среднего зачёта гонки; ни один участник не достигает порога в "+percent(r.no_hit_frequency)+" траекторий. При ничьей единичный зачёт делится поровну. W — отдельная физическая доля реализации плана.","table-note"));}
    }
    select.addEventListener("change",update);update();return holder;
  }
  function precision(caseData){
    const details=el("details",null,"card numeric-details");details.append(el("summary","Численная точность и поиск · отдельно от правил"));
    const grid=el("div",null,"details-grid"),left=el("div"),right=el("div"),dl=el("dl",null,"settings");
    left.append(el("h4","Зафиксированные вычислительные настройки"));
    const labels={pivotal_samples:"Выборок решающего голоса",action_candidates:"Кандидатов действия власти",coup_grid:"Точек сетки переворота",block_size:"Размер вычислительного блока",exact_limit:"Порог малого точного узла",force_approx:"Принудительное приближение",nonlinear_subproject_values:"Нелинейный оракул дочернего проекта"};
    Object.entries(caseData.numerical_precision.current).forEach(([key,v])=>{dl.append(el("dt",labels[key]||key),el("dd",typeof v==="boolean"?(v?"да":"нет"):v));});left.append(dl);
    right.append(el("h4","Поиск и независимое уточнение"),el("p",caseData.search.method||"Фиксированный перенос прежних GDP-правил."),el("p","Профилей поиска: "+caseData.search.evaluated_profiles+". Финальные кандидаты выбраны на "+caseData.search.selection_split+" до финальной выборки."));
    const inf=caseData.numerical_precision.refinement_error_inference;
    if(inf)right.append(el("p","Уточнение: семейство α="+num(inf.familywise_alpha,3)+", запланированных сравнений "+inf.planned_objective_comparisons+". Нижний хвост и разрешение bootstrap проверяются отдельно."));
    grid.append(left,right);details.append(grid);return details;
  }
  function matrix(caseData){
    if(!caseData.validation_matrix.length)return document.createDocumentFragment();
    const details=el("details",null,"matrix-wrap");details.append(el("summary","Матрица классов: "+caseData.validation_matrix.length+" последовательностей в validation, "+Object.keys(caseData.profiles).length+" финальных профилей"));
    details.append(el("p","Ячейки — профили, выбранные по validation внутри каждой последовательности и цели. Это отбор кандидатов, не подтверждение превосходства класса. Метка «есть final» означает отдельную финальную оценку; остальные ячейки остаются validation и не являются финальными результатами.","table-note"));
    const rows=caseData.validation_matrix.map(row=>{
      const values=[row.sequence];
      state.data.objectives.forEach(objective=>{
        const c=row.objectives[objective],cell=el("div");
        if(!c){cell.append(el("span","Не измерено","not-measured"));}
        else{cell.append(el("span",formatted(c.value,objective),"cell-value"),el("span",c.rule_ids.join(" / ")+" · n="+c.n,"cell-meta"),el("span",c.final_evaluated?"есть final":"только validation",c.final_evaluated?"final-tag":"validation-tag"));}
        values.push(cell);
      });return values;
    });
    details.append(table(["Классы",...state.data.objectives.map(goal=>goals[goal])],rows,"matrix-table"));return details;
  }
  function renderCase(){
    const root=$("case-view");root.replaceChildren();
    const caseData=matching().find(c=>c.id===state.caseId);
    if(!caseData){const box=el("div",null,"empty-case");box.append(el("h3","Нет сценариев в выбранном разделе"),el("p","Охват задаётся сохранённым протоколом. Выберите другой этап, GDP или страну."));root.append(box);return;}
    if(caseData.status!=="completed"){
      const box=el("div",null,"empty-case");box.append(badge(state.data.labels.statuses[caseData.status]||"Не завершено","pending"),el("h3","Финальный результат пока не опубликован"),el("p","Для этого сценария нет полного набора завершённых и проверенных квитанций. Промежуточные числа не показаны."),el("p",caseData.id,"case-code"));root.append(box);return;
    }
    const goal=caseData.objectives[state.objective],header=el("div",null,"case-header"),head=el("div");
    head.append(el("h3",goals[state.objective]+" · "+countries[caseData.case.focal]),el("p",caseData.label),el("p",caseData.years+" лет · "+caseData.final_paths+" финальных траекторий на политику · "+(state.stage==="f2"?"прежние GDP-правила без нового поиска":"независимая финальная оценка зафиксированных кандидатов")));
    header.append(head,badge("Квитанции проверены","ok"));root.append(header);
    if(caseData.sensitivity_kind==="model_sensitivity")root.append(el("p","Это модельная чувствительность. Межсценарийные различия не превращаются здесь в новую численную границу ошибки.","notice"));
    if(caseData.case.world==="hegemon")root.append(el("p","Мировой узел — дополнительный реальный уровень. Его правило использует первый элемент профиля, а личность мирового лидера фиксируется этим сценарием.","notice"));
    const cards=el("div",null,"profile-grid");
    selectedEntries(goal).forEach(([family,id])=>cards.append(profileCard(family,caseData.profiles[id],state.objective)));root.append(cards);
    const chart=el("figure",null,"chart-card"),picture=el("picture"),source=el("source"),img=el("img");
    source.media="(max-width: 580px)";source.srcset=assetURL(caseData.charts_mobile[state.objective]);
    img.src=assetURL(caseData.charts[state.objective]);img.alt="Точечные оценки выбранных правил и скорректированные парные интервалы: "+goals[state.objective]+", "+caseData.id;img.loading="lazy";
    picture.append(source,img);
    const caption=el("figcaption","Столбцы показывают точечные оценки. Интервалы в нижней части относятся к парным разностям. Светлая область — ± оценка ошибки сохранённого уточнения; её область применимости проверяется в таблице. ");
    caption.append(link("Открыть SVG ↗",caseData.charts[state.objective]));
    chart.append(picture,caption);root.append(chart,comparisons(caseData,goal),countryTable(caseData,goal),observables(caseData,goal),precision(caseData),matrix(caseData));
    const evidence=el("p",null,"table-note");evidence.append(link("Квитанция и хеши сценария ↗","evidence/study/"+caseData.evidence.prefix+"complete.json"),document.createTextNode(" · "),link("Независимый аудит ↗","evidence/study/"+caseData.evidence.prefix+"audit.json"));root.append(evidence);
  }
  function f1(){
    const root=$("f1-view");root.replaceChildren();
    if(!state.data.f1.length){root.append(el("p","В эту сборку не включена завершённая квитанция независимого F1.","notice"));return;}
    state.data.f1.forEach((source,index)=>{
      const card=el("article",null,"f1-card");card.append(el("h3","Измерено "+source.completed_cases+" / "+source.planned_cases+" сценариев"),el("p","Эпоха "+source.epoch+" · "+(source.matches_main_engine_inputs?"исполняемый файл и входы совпадают с основной серией":"отдельная версия или основная серия пока отсутствует")));
      card.append(el("p","Статус: "+(source.measurement_completed?"измерения завершены в запрошенном объёме":"нет итоговой квитанции измерений")+". Автоматический научный допуск не выдаётся."));
      source.cases.forEach(c=>{
        const detail=el("details");detail.append(el("summary",c.case_id+" · "+c.measured_paths_per_profile+" траекторий на профиль"),el("p",(c.kind==="model_sensitivity"?"Модельная чувствительность: ":"Численное измерение: ")+c.error_scope));
        if(c.deterministic_checks&&Object.keys(c.deterministic_checks).length)detail.append(el("p","Вычислительные блоки и/или повтор с другим числом работников: точное совпадение сохранённых выходов. Совпадение полного внутреннего состояния заявляется только при сохранённом state digest."));
        const points=(c.point_contrasts||[]).filter(row=>row.objective===state.objective);
        if(points.length){
          detail.append(el("p","Строгих смен знака по всем целям этого измерения: "+c.point_sign_changes+". Точечные контрасты ниже описывают только данный F1-сценарий; интервалы ошибки остаются отдельным свидетельством."));
          detail.append(table(["Сопоставление","Профили","Эталонная ветка","Приближённая ветка","Знак"],points.map(row=>[row.pair,(row.a_sequence||row.a)+" − "+(row.b_sequence||row.b),delta(row.reference_difference,state.objective),delta(row.approximate_difference,state.objective),row.sign_changed?"Меняется":row.zero_vs_nonzero?"Числ. равенство ↔ различие":"Сохранён"])));
        }
        const rows=[];
        Object.entries(c.comparison_reports).forEach(([pair,report])=>{
          (report.contrasts||[]).forEach(r=>{
            const interval=(r.contrast_error_intervals||{})[state.objective]||{};
            rows.push([pair,r.a+" / "+r.b,delta(r.contrast_absolute_errors[state.objective],state.objective),Number.isFinite(interval.absolute_upper_bound)?delta(interval.absolute_upper_bound,state.objective):"—",interval.eligible_for_error_allowance?"Для этого конечного уточнения":"Не даёт допуска точности"]);
          });
        });
        if(rows.length)detail.append(table(["Сопоставление","Профили","Наблюдаемая ошибка","Верхняя оценка","Применимость"],rows));
        if(c.kind==="model_sensitivity"){
          const sensitivity=[];
          Object.entries(c.comparison_reports).forEach(([pair,report])=>Object.entries(report.profiles||{}).forEach(([profile,goal])=>{
            const r=goal[state.objective];
            if(r)sensitivity.push([pair,profile,delta(r.difference,state.objective),"["+delta(r.lower,state.objective)+"; "+delta(r.upper,state.objective)+"]","Изменение модели, не численная ошибка"]);
          }));
          if(sensitivity.length)detail.append(table(["Сценарии","Профиль","Разность","Интервал","Область"],sensitivity));
        }
        detail.append(link("Полное свидетельство ↗","evidence/f1-"+(index+1)+"/"+c.evidence_path,"text-link"));card.append(detail);
      });root.append(card);
    });
  }
  function provenance(){
    const root=$("provenance");root.replaceChildren();
    Object.entries(state.data.provenance).forEach(([key,v])=>{if(typeof v==="string"){root.append(el("dt",key),el("dd",v));}});
    const raw=(state.data.evidence_files||[]).filter(row=>Object.hasOwn(row,"raw_included"));
    const label=el("p","Сырые NDJSON.gz: "+raw.filter(row=>row.raw_included).length+" / "+raw.length+" использованных завершённых заданий включены в публикацию. Адреса и SHA256 каждого файла находятся в индексе.","raw-index");
    label.append(document.createTextNode(" "),link("Открыть индекс ↗","data/raw_files.csv"));$("provenance-details").after(label);
  }
  async function init(){
    try{
      const response=await fetch(assetURL("data/publication.json"),{cache:"no-cache"});
      if(!response.ok)throw new Error("HTTP "+response.status);
      const data=await response.json();
      if(data.schema!=="recursive-f-publication/1")throw new Error("Неподдерживаемая версия данных");
      state.data=data;selectionFromURL();
      Object.entries(goals).forEach(([id,label])=>option($("objective"),id,label,id===state.objective));
      $("synthetic-warning").hidden=!data.synthetic_fixture;
      coverage();refreshFilters();f1();provenance();
      $("measure").addEventListener("change",e=>{state.measure=e.target.value;state.caseId=null;refreshFilters();});
      $("focal").addEventListener("change",e=>{state.focal=e.target.value;state.caseId=null;refreshFilters();});
      $("objective").addEventListener("change",e=>{state.objective=e.target.value;renderCase();remember();f1();});
      $("structure").addEventListener("change",e=>{state.caseId=e.target.value;renderCase();remember();});
      document.querySelectorAll("[data-stage]").forEach(button=>button.addEventListener("click",()=>{state.stage=button.dataset.stage;state.caseId=null;refreshFilters();}));
    }catch(error){const status=$("load-status");status.classList.add("notice-danger");status.textContent="Данные не загружены: "+error.message+". Статический отчёт и файлы данных доступны по ссылкам выше.";}
  }
  init();
})();

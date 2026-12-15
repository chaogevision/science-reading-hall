(() => {
  "use strict";

  const catalog = window.SCIENCE_CATALOG;
  const $ = (id) => document.getElementById(id);
  if (!catalog) {
    $("coverage").textContent = "文章目录文件缺失，请检查解压后的文件夹。";
    return;
  }

  const topicNames = new Map([
    ["astronomy", "天文学"], ["biodiversity-and-conservation", "生物多样性与保护"],
    ["biology", "生物学"], ["chemistry", "化学"], ["energy-and-climate", "能源与气候"],
    ["food-and-agriculture", "粮食与农业"], ["health-and-medicine", "健康与医学"],
    ["paleoscience", "古生物与史前科学"], ["physics", "物理学"], ["pollution", "污染"],
    ["social-science", "社会科学"], ["technology", "科技"], ["water-resources", "水资源"],
  ]);
  const levelNames = new Map([
    ["elementary-school", "小学"], ["middle-school", "初中"],
    ["high-school-lower", "高中基础"], ["high-school-upper", "高中进阶"],
  ]);
  const sortNames = new Set(["latest", "earliest", "ready"]);
  const pageSize = 12;
  const articles = catalog.articles;
  const keywordNames = new Map(Object.entries(catalog.keywordNames || {}));
  const searchText = new Map(articles.map((article) => [article.slug, [
    article.titleCn, article.title, article.subtitle, article.summaryCn,
    ...article.keywords, ...article.keywords.map((keyword) => keywordNames.get(keyword)),
    ...article.topics.map((topic) => topicNames.get(topic)),
    ...article.levels.map((level) => levelNames.get(level)),
  ].filter(Boolean).join(" ").normalize("NFKC").toLowerCase()]));

  const topicCounts = new Map();
  const keywordCounts = new Map();
  for (const article of articles) {
    for (const topic of article.topics) topicCounts.set(topic, (topicCounts.get(topic) ?? 0) + 1);
    for (const keyword of article.keywords) keywordCounts.set(keyword, (keywordCounts.get(keyword) ?? 0) + 1);
  }

  let state = readState();

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }

  function svgIcon(viewBox, size, paths) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", viewBox);
    svg.setAttribute("width", String(size));
    svg.setAttribute("height", String(size));
    svg.setAttribute("fill", "none");
    svg.setAttribute("aria-hidden", "true");
    for (const attrs of paths) {
      const path = document.createElementNS(ns, "path");
      for (const [k, v] of Object.entries(attrs)) path.setAttribute(k, v);
      svg.append(path);
    }
    return svg;
  }

  function audioWaveIcon() {
    return svgIcon("0 0 16 16", 13, [
      { d: "M3 6.5V9.5M6 4.5V11.5M9 3V13M12 5.5V10.5", stroke: "currentColor", "stroke-width": "1.6", "stroke-linecap": "round" },
    ]);
  }

  function arrowRightIcon() {
    return svgIcon("0 0 16 16", 14, [
      { d: "M3.5 8H12.5M9 4.5L12.5 8L9 11.5", stroke: "currentColor", "stroke-width": "1.7", "stroke-linecap": "round", "stroke-linejoin": "round" },
    ]);
  }

  function externalIcon() {
    return svgIcon("0 0 16 16", 13, [
      { d: "M6 3.5H12.5V10M12.5 3.5L6.5 9.5M10.5 11.5V12.5H3.5V5.5H4.5", stroke: "currentColor", "stroke-width": "1.5", "stroke-linecap": "round", "stroke-linejoin": "round" },
    ]);
  }

  function readState() {
    const parameters = new URLSearchParams(location.hash.slice(1));
    const topic = parameters.get("topic");
    const level = parameters.get("level");
    const keyword = parameters.get("keyword");
    const sort = parameters.get("sort");
    return {
      search: (parameters.get("q") || "").slice(0, 160),
      topic: topicNames.has(topic) ? topic : "",
      level: levelNames.has(level) ? level : "",
      keyword: keywordCounts.has(keyword) ? keyword : "",
      sort: sortNames.has(sort) ? sort : "latest",
      ready: parameters.get("ready") === "1",
      page: Math.max(1, Number.parseInt(parameters.get("page"), 10) || 1),
    };
  }

  function storeState() {
    const parameters = new URLSearchParams();
    if (state.search) parameters.set("q", state.search);
    if (state.topic) parameters.set("topic", state.topic);
    if (state.level) parameters.set("level", state.level);
    if (state.keyword) parameters.set("keyword", state.keyword);
    if (state.sort !== "latest") parameters.set("sort", state.sort);
    if (state.ready) parameters.set("ready", "1");
    if (state.page > 1) parameters.set("page", String(state.page));
    const hash = parameters.size ? `#${parameters}` : "#library";
    history.replaceState(null, "", hash);
  }

  function update(changes, startFromFirst = true) {
    if (startFromFirst) state.page = 1;
    Object.assign(state, changes);
    render();
    storeState();
  }

  function filters(rootId, field, options, counts) {
    const root = $(rootId);
    return options.map(([id, label]) => {
      const button = element("button");
      button.type = "button";
      button.append(element("span", "", label));
      if (counts) button.append(element("span", "count", String(id ? counts.get(id) ?? 0 : articles.length)));
      button.addEventListener("click", () => update({ [field]: id }));
      root.append(button);
      return [id, button];
    });
  }

  const topics = filters("topics", "topic", [["", "全部主题"], ...topicNames], topicCounts);
  const levels = filters("levels", "level", [["", "全部级别"], ...levelNames]);
  for (const [keyword, count] of [...keywordCounts].sort(([a], [b]) =>
    (keywordNames.get(a) || a).localeCompare(keywordNames.get(b) || b, "zh-CN"))) {
    const option = element("option", "", `${keywordNames.get(keyword) || keyword} · ${keyword}（${count}）`);
    option.value = keyword;
    $("keyword-select").append(option);
  }

  function external(label, url, className, withIcon = false) {
    const link = element("a", className);
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.append(document.createTextNode(label));
    if (withIcon) link.append(externalIcon());
    return link;
  }

  function card(article) {
    const isReady = Boolean(article.lesson);
    const node = element("article", `article-card ${isReady ? "is-ready" : "is-pending"}`);
    node.dataset.slug = article.slug;

    if (article.cover) {
      const media = element("div", "card-media");
      const image = element("img", "card-cover");
      image.src = article.cover;
      image.alt = "";
      image.loading = "lazy";
      image.width = 480;
      image.height = 270;
      media.append(image);
      if (isReady) {
        const ribbon = element("span", "ready-ribbon");
        ribbon.setAttribute("aria-hidden", "true");
        ribbon.append(audioWaveIcon(), document.createTextNode("可点读"));
        media.append(ribbon);
      }
      node.append(media);
    }

    const main = element("div", "card-main");
    const meta = element("div", "card-meta");
    const topicLabel = topicNames.get(state.topic || article.topics[0]);
    if (topicLabel) meta.append(element("span", "topic", topicLabel));
    const levelLabels = article.levels.map((level) => levelNames.get(level)).filter(Boolean);
    if (levelLabels.length) meta.append(element("span", "level", levelLabels.join(" · ")));
    if (article.month) meta.append(element("span", "month", article.month));

    const heading = element("h3");
    const displayTitle = article.titleCn || article.title;
    const title = isReady ? element("a", "", displayTitle) : external(displayTitle, article.url);
    if (isReady) title.href = article.lesson;
    if (!article.titleCn) title.lang = "en";
    heading.append(title);
    main.append(meta, heading);

    if (article.titleCn) {
      const originalTitle = element("p", "article-title-en", article.title);
      originalTitle.lang = "en";
      main.append(originalTitle);
    }

    if (article.summaryCn) {
      main.append(element("p", "article-summary", article.summaryCn));
    }

    const actions = element("div", "card-actions");
    const source = external("查看原文", article.url, "source", true);
    const pdf = external("下载 PDF", article.pdfUrl, "pdf", true);
    if (isReady) {
      const lesson = element("a", "button read");
      lesson.href = article.lesson;
      lesson.append(document.createTextNode("开始点读"), arrowRightIcon());
      actions.append(lesson, source, pdf);
    } else {
      actions.append(element("span", "status", "待转换"), source, pdf);
    }
    main.append(actions);
    node.append(main);
    return node;
  }

  function hasActiveFilters() {
    return Boolean(state.search || state.topic || state.level || state.keyword || state.ready || state.sort !== "latest");
  }

  function render() {
    for (const [key, button] of topics) button.setAttribute("aria-pressed", key === state.topic);
    for (const [key, button] of levels) button.setAttribute("aria-pressed", key === state.level);
    $("keyword-select").value = state.keyword;
    if ($("search-input").value !== state.search) $("search-input").value = state.search;
    $("sort").value = state.sort;
    $("ready-only").checked = state.ready;

    const clearInline = $("clear-filters");
    if (clearInline) clearInline.hidden = !hasActiveFilters();

    const terms = state.search.normalize("NFKC").toLowerCase().trim().split(/\s+/).filter(Boolean);
    const matched = articles.filter((article) => (
      (!state.ready || article.lesson) && (!state.topic || article.topics.includes(state.topic)) &&
      (!state.level || article.levels.includes(state.level)) && (!state.keyword || article.keywords.includes(state.keyword)) &&
      terms.every((term) => searchText.get(article.slug).includes(term))
    ));
    if (state.sort === "earliest") matched.reverse();
    if (state.sort === "ready") matched.sort((a, b) => Number(Boolean(b.lesson)) - Number(Boolean(a.lesson)));

    const pages = Math.max(1, Math.ceil(matched.length / pageSize));
    state.page = Math.min(state.page, pages);
    const first = (state.page - 1) * pageSize;
    $("article-list").replaceChildren(...matched.slice(first, first + pageSize).map(card));
    $("results-count").textContent = `${matched.length} 篇文章`;
    $("empty").hidden = matched.length > 0;
    $("pagination").hidden = pages < 2;
    $("previous").disabled = state.page === 1;
    $("next").disabled = state.page === pages;
    $("page-label").textContent = `第 ${state.page} / ${pages} 页`;
  }

  function turnPage(step) {
    update({ page: state.page + step }, false);
    $("library").scrollIntoView({ block: "start" });
  }

  function resetAllFilters() {
    update({ search: "", topic: "", level: "", keyword: "", ready: false, sort: "latest" });
    $("search-input").focus();
  }

  const ready = articles.filter((article) => article.lesson);
  $("coverage").textContent = `官网收录 ${articles.length} 篇 · 可点读 ${ready.length} 篇`;
  if ($("hero-ready-count")) $("hero-ready-count").textContent = String(ready.length);
  if ($("hero-total-count")) $("hero-total-count").textContent = String(articles.length);

  const featured = ready.find((article) => article.slug === "what-clues-does-an-asteroid-hold-about-life-on-earth");
  if (featured) {
    const heroLink = $("hero-link");
    heroLink.href = featured.lesson;
    const labelSpan = heroLink.querySelector("span");
    if (labelSpan) labelSpan.textContent = "点读小行星这篇";
    else heroLink.textContent = "点读小行星这篇";
  }

  function receiveSearch(event) {
    if (!event.isComposing) update({ search: event.target.value.slice(0, 160) });
  }
  $("search-input").addEventListener("input", receiveSearch);
  $("search-input").addEventListener("compositionend", receiveSearch);
  $("ready-only").addEventListener("change", (event) => update({ ready: event.target.checked }));
  $("keyword-select").addEventListener("change", (event) => update({ keyword: event.target.value }));
  $("sort").addEventListener("change", (event) => update({ sort: event.target.value }));
  $("previous").addEventListener("click", () => turnPage(-1));
  $("next").addEventListener("click", () => turnPage(1));
  $("reset").addEventListener("click", resetAllFilters);
  if ($("clear-filters")) $("clear-filters").addEventListener("click", resetAllFilters);

  window.addEventListener("hashchange", () => {
    if (location.hash && location.hash !== "#library") {
      state = readState();
      render();
    }
  });
  render();
})();

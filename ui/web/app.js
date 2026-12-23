/* pdf2zh 浏览器界面逻辑：单个 PDF 拖入、参数配置、翻译轮询、PDF 预览。 */
(function () {
  'use strict';

  var $ = function (id) { return document.getElementById(id); };

  var state = {
    meta: null,
    cfg: null,
    apiValues: {},
    apiInputs: {},
    file: null,
    currentId: '',
    pageEls: [],
    sizes: [],
    zoom: 1,
    dark: false,
    busy: false,
    uploading: false,
    job: null,
    shownJobId: 0,
    outputs: {},
    currentPage: 1,
    thumbsReady: false,
    fullscreen: false,
    scanAuto: false,
    saveTimer: null,
    pollBusy: false,
    dialogCb: null
  };

  // ── 网络 ──
  function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || 'GET', headers: {} };
    if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    return fetch(path, init).then(function (r) { return r.json(); });
  }

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  // ── 弹窗 ──
  function showDialog(title, msg, cb) {
    $('dialogTitle').textContent = title;
    $('dialogMsg').textContent = msg;
    state.dialogCb = cb || null;
    $('dialogMask').hidden = false;
    $('dialogOk').focus();
  }
  function closeDialog() {
    $('dialogMask').hidden = true;
    var cb = state.dialogCb;
    state.dialogCb = null;
    if (cb) cb();
  }

  // ── 主题 ──
  function applyTheme(dark) {
    state.dark = !!dark;
    document.documentElement.dataset.theme = state.dark ? 'dark' : 'light';
    $('themeBtn').textContent = state.dark ? '白天' : '夜晚';
  }

  // ── 配置 ──
  function collectConfig(includeApi) {
    var c = {
      service: $('serviceSelect').value,
      lang_from: $('langFrom').value,
      lang_to: $('langTo').value,
      page_range: $('pageSelect').value,
      threads: parseInt($('threads').value, 10) || 4,
      skip_subset_fonts: $('skipFonts').checked,
      ignore_cache: $('ignoreCache').checked,
      auto_glossary: $('autoGlossary').checked,
      auto_open: $('autoOpen').checked,
      chunk_enabled: $('chunkEnabled').checked,
      chunk_size: parseInt($('chunkSize').value, 10) || 50,
      chunk_delay: parseInt($('chunkDelay').value, 10) || 0,
      scan_mode: $('scanMode').checked,
      ocr_mode: $('ocrMode').checked,
      translate_tables: $('translateTables').checked,
      translate_figures: $('translateFigures').checked,
      vfont: $('vfont').value,
      prompt: $('prompt').value,
      glossary: $('glossary').value,
      dark_mode: state.dark
    };
    if (includeApi && $('serviceSelect').value === 'AI' && state.meta) {
      c.api = {};
      (state.meta.services.AI.envs || []).forEach(function (e) {
        c.api[e.name] = (state.apiValues[e.name] || '').trim();
      });
    }
    return c;
  }

  function saveConfigNow() {
    return api('/api/config', { method: 'POST', body: collectConfig(true) }).catch(function () {});
  }

  function saveConfigDebounced() {
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(saveConfigNow, 250);
  }

  function populateSelect(sel, items) {
    sel.innerHTML = '';
    items.forEach(function (it) {
      var o = document.createElement('option');
      o.value = it;
      o.textContent = it;
      sel.appendChild(o);
    });
  }

  function setSelect(sel, val) {
    for (var i = 0; i < sel.options.length; i++) {
      if (sel.options[i].value === val) { sel.selectedIndex = i; return; }
    }
  }

  function applyConfig(cfg) {
    setSelect($('serviceSelect'), cfg.service || 'Bing');
    setSelect($('langFrom'), cfg.lang_from || 'English');
    setSelect($('langTo'), cfg.lang_to || '简体中文');
    setSelect($('pageSelect'), cfg.page_range || '全部页面');
    $('threads').value = cfg.threads || 4;
    $('skipFonts').checked = !!cfg.skip_subset_fonts;
    $('ignoreCache').checked = !!cfg.ignore_cache;
    $('autoGlossary').checked = !!cfg.auto_glossary;
    $('autoOpen').checked = cfg.auto_open !== false;
    $('chunkEnabled').checked = !!cfg.chunk_enabled;
    $('chunkSize').value = cfg.chunk_size || 50;
    $('chunkDelay').value = cfg.chunk_delay === 0 ? 0 : (cfg.chunk_delay || 10);
    $('scanMode').checked = !!cfg.scan_mode;
    $('ocrMode').checked = !!cfg.ocr_mode;
    $('translateTables').checked = !!cfg.translate_tables;
    $('translateFigures').checked = !!cfg.translate_figures;
    $('vfont').value = cfg.vfont || '';
    $('prompt').value = cfg.prompt || '';
    $('glossary').value = cfg.glossary || '';
    $('customPages').hidden = $('pageSelect').value !== '自定义';
    $('chunkSize').disabled = !$('chunkEnabled').checked;
    $('chunkDelay').disabled = !$('chunkEnabled').checked;
    applyTheme(cfg.dark_mode);
  }

  // ── 翻译服务配置区（内联） ──
  function buildApiInputs(service) {
    var panel = $('apiPanel');
    var info = state.meta.services[service] || { hint: '', envs: [] };
    $('serviceHint').textContent = info.hint || '';
    panel.innerHTML = '';
    state.apiInputs = {};
    if (!info.envs || !info.envs.length) {
      panel.hidden = true;
      return;
    }
    panel.hidden = false;
    info.envs.forEach(function (e) {
      var row = document.createElement('div');
      row.className = 'api-row';
      var lab = document.createElement('label');
      lab.className = 'hint-text';
      lab.textContent = e.label;
      lab.title = e.name;
      var inp = document.createElement('input');
      inp.className = 'ctrl';
      inp.type = e.password ? 'password' : 'text';
      inp.placeholder = e.placeholder || '';
      inp.value = state.apiValues[e.name] || '';
      inp.addEventListener('input', function () {
        state.apiValues[e.name] = inp.value;
        saveConfigDebounced();
      });
      row.appendChild(lab);
      row.appendChild(inp);
      panel.appendChild(row);
      state.apiInputs[e.name] = inp;
    });
    var tip = document.createElement('div');
    tip.className = 'hint-text';
    tip.textContent = 'API 地址、密钥、模型填完自动保存';
    panel.appendChild(tip);
  }

  function onServiceChange() {
    buildApiInputs($('serviceSelect').value);
    saveConfigNow();
  }

  function currentEnvs() {
    var envs = {};
    Object.keys(state.apiInputs).forEach(function (k) {
      var v = (state.apiValues[k] || '').trim();
      if (v) envs[k] = v;
    });
    return envs;
  }

  // ── 单个 PDF 上传 ──
  function applyAutos(meta) {
    var a = meta.autos || {};
    if (a.ocr) {
      if (!$('ocrMode').checked) {
        $('ocrMode').checked = true;
        setStatus('检测到纯扫描件，已自动开启 OCR');
      }
    } else if (a.scan) {
      if (!$('scanMode').checked) {
        $('scanMode').checked = true;
        state.scanAuto = true;
        setStatus('检测到扫描版 PDF，已自动勾选「扫描版 PDF」避免重影');
      }
    } else if (state.scanAuto) {
      $('scanMode').checked = false;
      state.scanAuto = false;
    }
    if (a.chunk && !$('chunkEnabled').checked) {
      $('chunkEnabled').checked = true;
      $('chunkSize').disabled = false;
      $('chunkDelay').disabled = false;
      setStatus('共 ' + meta.pages + ' 页，已自动开启分块翻译');
    }
  }

  function setFile(meta) {
    state.file = meta;
    state.currentId = meta.id;
    clearOutputs();
    applyAutos(meta);
    loadPreview(meta);
    setStatus('就绪');
  }

  function uploadSingle(file) {
    if (!file) return;
    if (state.busy) {
      showDialog('提示', '正在翻译中，请先取消或等待完成');
      return;
    }
    if (!/\.pdf$/i.test(file.name || '')) {
      showDialog('无法添加', '只能拖入 PDF 文件');
      return;
    }
    if (state.uploading) return;
    state.uploading = true;
    setStatus('正在载入 PDF…');
    fetch('/api/upload?name=' + encodeURIComponent(file.name), { method: 'POST', body: file })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        state.uploading = false;
        if (data.ok) {
          setFile(data.file);
        } else {
          setStatus('就绪');
          showDialog('添加失败', data.error || '未知错误');
        }
      })
      .catch(function (e) {
        state.uploading = false;
        setStatus('就绪');
        showDialog('添加失败', String(e));
      });
  }

  function handleDroppedFiles(fileList) {
    if (!fileList || !fileList.length) return;
    var pdfs = [];
    for (var i = 0; i < fileList.length; i++) {
      if (/\.pdf$/i.test(fileList[i].name || '')) pdfs.push(fileList[i]);
    }
    if (!pdfs.length) {
      showDialog('无法添加', '只能拖入 PDF 文件');
      return;
    }
    if (pdfs.length > 1) setStatus('一次只支持一个 PDF，已使用第一个文件');
    uploadSingle(pdfs[0]);
  }

  // ── 预览 ──
  function setDocControls(on) {
    ['prevBtn', 'nextBtn', 'zoomOutBtn', 'zoomInBtn', 'fitBtn', 'thumbsBtn', 'fullscreenBtn']
      .forEach(function (b) { $(b).disabled = !on; });
    $('pageInput').disabled = !on;
    $('pageTotal').textContent = on ? ('/ ' + state.sizes.length) : '/ 0';
  }

  function clearPreview() {
    state.pageEls = [];
    state.sizes = [];
    $('previewPages').innerHTML = '';
    $('thumbList').innerHTML = '';
    $('thumbList').hidden = true;
    state.thumbsReady = false;
    $('previewHint').textContent = '把单个 PDF 拖到这里';
    $('previewHint').hidden = false;
    state.currentPage = 1;
    $('pageInput').value = '1';
    $('zoomLabel').textContent = '100%';
    setDocControls(false);
  }

  function loadPreview(meta) {
    var scroller = $('previewScroll');
    $('previewPages').innerHTML = '';
    $('thumbList').innerHTML = '';
    $('thumbList').hidden = true;
    state.thumbsReady = false;
    state.sizes = meta.sizes || [];
    state.pageEls = [];
    state.currentPage = 1;
    $('pageInput').value = '1';
    $('previewHint').hidden = true;

    var maxW = 1;
    for (var i = 0; i < Math.min(30, state.sizes.length); i++) {
      maxW = Math.max(maxW, state.sizes[i][0]);
    }
    var vpW = Math.max(200, scroller.clientWidth - 24);
    state.zoom = clamp(vpW / maxW, 0.2, 3.0);

    var frag = document.createDocumentFragment();
    state.sizes.forEach(function (sz, idx) {
      var frame = document.createElement('div');
      frame.className = 'page-frame';
      frame.dataset.page = String(idx);
      var img = document.createElement('img');
      img.loading = 'lazy';
      img.alt = '第 ' + (idx + 1) + ' 页';
      frame.appendChild(img);
      frag.appendChild(frame);
      state.pageEls.push(frame);
    });
    $('previewPages').appendChild(frag);
    setDocControls(true);
    layoutPages();
    $('zoomLabel').textContent = Math.round(state.zoom * 100) + '%';
    scroller.scrollTop = 0;
  }

  function layoutPages() {
    var dpr = Math.max(1, window.devicePixelRatio || 1);
    state.pageEls.forEach(function (el, i) {
      var sz = state.sizes[i] || [595, 842];
      var w = Math.max(40, Math.round(sz[0] * state.zoom));
      var h = Math.max(40, Math.round(sz[1] * state.zoom));
      el.style.width = w + 'px';
      el.style.height = h + 'px';
      var img = el.firstElementChild;
      var srcW = clamp(Math.round(sz[0] * state.zoom * dpr), 40, 2400);
      if (img && img.dataset.w !== String(srcW)) {
        img.dataset.w = String(srcW);
        img.src = '/api/file/' + state.currentId + '/preview?page=' + i + '&width=' + srcW;
      }
    });
  }

  function setCurrentPage(n, fromScroll) {
    var total = state.pageEls.length;
    if (!total) return;
    n = clamp(n, 1, total);
    state.currentPage = n;
    if (!fromScroll || document.activeElement !== $('pageInput')) {
      $('pageInput').value = String(n);
    }
    var items = $('thumbList').children;
    for (var i = 0; i < items.length; i++) {
      items[i].classList.toggle('active', i === n - 1);
    }
  }

  function goToPage(n) {
    var total = state.pageEls.length;
    if (!total) return;
    n = clamp(parseInt(n, 10) || 1, 1, total);
    var el = state.pageEls[n - 1];
    $('previewScroll').scrollTop = Math.max(0, el.offsetTop - 12);
    setCurrentPage(n, false);
  }

  function updateCurrentFromScroll() {
    var total = state.pageEls.length;
    if (!total) return;
    var scroller = $('previewScroll');
    var mid = scroller.scrollTop + scroller.clientHeight / 2;
    var best = state.currentPage, bestD = Infinity;
    for (var i = 0; i < total; i++) {
      var el = state.pageEls[i];
      var c = el.offsetTop + el.offsetHeight / 2;
      var d = Math.abs(c - mid);
      if (d < bestD) { bestD = d; best = i + 1; }
    }
    if (best !== state.currentPage) setCurrentPage(best, true);
  }

  function setZoom(z) {
    if (!state.pageEls.length) return;
    state.zoom = clamp(z, 0.2, 4.0);
    $('zoomLabel').textContent = Math.round(state.zoom * 100) + '%';
    layoutPages();
    goToPage(state.currentPage);
  }

  function fitWidth() {
    if (!state.sizes.length) return;
    var maxW = 1;
    for (var i = 0; i < Math.min(30, state.sizes.length); i++) {
      maxW = Math.max(maxW, state.sizes[i][0]);
    }
    var vpW = Math.max(200, $('previewScroll').clientWidth - 24);
    setZoom(vpW / maxW);
  }

  function toggleThumbs() {
    if (!state.pageEls.length) return;
    var box = $('thumbList');
    var show = box.hidden;
    box.hidden = !show;
    $('thumbsBtn').classList.toggle('toggled', show);
    if (show && !state.thumbsReady) {
      state.thumbsReady = true;
      var n = Math.min(state.sizes.length, 300);
      var frag = document.createDocumentFragment();
      for (var i = 0; i < n; i++) {
        (function (idx) {
          var item = document.createElement('div');
          item.className = 'thumb-item';
          var img = document.createElement('img');
          img.loading = 'lazy';
          img.src = '/api/file/' + state.currentId + '/thumb?page=' + idx;
          var label = document.createElement('span');
          label.textContent = '第 ' + (idx + 1) + ' 页';
          item.appendChild(img);
          item.appendChild(label);
          item.addEventListener('click', function () { goToPage(idx + 1); });
          frag.appendChild(item);
        })(i);
      }
      box.appendChild(frag);
      setCurrentPage(state.currentPage, false);
    }
  }

  function toggleFullscreen() {
    if (state.fullscreen) {
      state.fullscreen = false;
      document.body.classList.remove('preview-full');
      $('fullscreenBtn').textContent = '全屏';
      if (document.fullscreenElement) document.exitFullscreen().catch(function () {});
    } else {
      state.fullscreen = true;
      document.body.classList.add('preview-full');
      $('fullscreenBtn').textContent = '退出全屏';
      var el = document.documentElement;
      if (el.requestFullscreen) el.requestFullscreen().catch(function () {});
    }
  }

  // ── 翻译任务 ──
  function setStatus(text) { $('statusLabel').textContent = text; }

  function setProgress(pct, done) {
    $('progressBar').style.width = clamp(pct, 0, 100) + '%';
    $('progressBar').classList.toggle('done', !!done);
  }

  function setBusy(busy) {
    state.busy = busy;
    $('translateBtn').disabled = busy;
    $('previewFirstBtn').disabled = busy;
    $('cancelBtn').disabled = !busy;
    if (busy) $('openOutputBtn').disabled = true;
  }

  function clearOutputs() {
    state.outputs = {};
    $('openOutputBtn').disabled = true;
    setProgress(0, false);
  }

  function showOutputs(outputs) {
    state.outputs = outputs || {};
    $('openOutputBtn').disabled = !(state.outputs.mono && state.outputs.mono.token);
  }

  function openOutput() {
    var o = state.outputs.mono;
    if (!o || !o.token) return;
    api('/api/open/' + o.token, { method: 'POST', body: {} }).then(function (res) {
      if (res && res.ok === false) showDialog('提示', res.error || '无法打开译文');
    }).catch(function (e) { showDialog('提示', String(e)); });
  }

  function startTranslation(opts) {
    opts = opts || {};
    if (state.busy) return;
    if (!state.file) { showDialog('提示', '请先将单个 PDF 拖到右侧预览区'); return; }
    setStatus('正在翻译…');
    clearOutputs();
    setBusy(true);
    var body = {
      fileIds: [state.file.id],
      service: $('serviceSelect').value,
      langFrom: $('langFrom').value,
      langTo: $('langTo').value,
      pageChoice: opts.pageChoice || $('pageSelect').value,
      customPages: (opts.pageChoice || $('pageSelect').value) === '自定义' ? $('customPages').value : '',
      threads: parseInt($('threads').value, 10) || 4,
      envs: currentEnvs(),
      prompt: $('prompt').value,
      skipFonts: $('skipFonts').checked,
      autoGlossary: $('autoGlossary').checked,
      ignoreCache: $('ignoreCache').checked,
      vfont: $('vfont').value,
      chunkEnabled: $('chunkEnabled').checked,
      chunkSize: parseInt($('chunkSize').value, 10) || 50,
      chunkDelay: parseInt($('chunkDelay').value, 10) || 0,
      scanMode: $('scanMode').checked,
      ocrMode: $('ocrMode').checked,
      translateTables: $('translateTables').checked,
      translateFigures: $('translateFigures').checked,
      glossary: $('glossary').value,
      autoOpen: $('autoOpen').checked,
      saveConfig: opts.saveConfig !== false,
      config: collectConfig(true)
    };
    api('/api/translate', { method: 'POST', body: body }).then(function (res) {
      if (!res.ok) {
        setBusy(false);
        setStatus('就绪');
        showDialog('无法开始翻译', res.error || '未知错误');
      }
    }).catch(function (e) {
      setBusy(false);
      setStatus('就绪');
      showDialog('无法开始翻译', String(e));
    });
  }

  function previewFirstPage() {
    if (!state.file) { showDialog('提示', '请先将单个 PDF 拖到右侧预览区'); return; }
    startTranslation({ pageChoice: '仅首页', saveConfig: false });
  }

  function cancelTranslation() {
    api('/api/cancel', { method: 'POST', body: {} }).catch(function () {});
    setStatus('正在取消…');
  }

  function handleJob(job) {
    if (!job) return;
    state.job = job;
    if (job.state === 'running') {
      if (!state.busy) setBusy(true);
      setProgress(job.progress || 0, false);
      if (job.desc) setStatus(job.desc);
      if (job.outputs && job.outputs.mono) showOutputs(job.outputs);
      return;
    }
    if (state.busy) setBusy(false);
    if (job.state === 'idle') return;
    if (job.state === 'done') {
      if (state.shownJobId !== job.id) {
        state.shownJobId = job.id;
        setProgress(100, true);
        setStatus('翻译完成');
        showOutputs(job.outputs);
      } else if (job.outputs) {
        showOutputs(job.outputs);
      }
      return;
    }
    if (job.state === 'error') {
      if (state.shownJobId !== job.id) {
        state.shownJobId = job.id;
        setStatus('翻译失败');
        showDialog('翻译失败', job.error || '翻译失败');
      }
      return;
    }
    if (job.state === 'cancelled') {
      if (state.shownJobId !== job.id) {
        state.shownJobId = job.id;
        setStatus('已取消');
      }
    }
  }

  function pollState() {
    if (state.pollBusy) return;
    state.pollBusy = true;
    api('/api/job').then(function (data) {
      state.pollBusy = false;
      if (!data || !data.ok) return;
      if (data.file && (!state.file || state.file.id !== data.file.id) && !state.uploading) {
        setFile(data.file);
      }
      if (data.file && state.file && state.file.id === data.file.id) state.file = data.file;
      handleJob(data.job);
    }).catch(function () { state.pollBusy = false; });
  }

  // ── 导入 / 导出 ──
  function downloadText(filename, text) {
    var blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function readTextFile(file) {
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onload = function () { resolve(String(reader.result || '')); };
      reader.onerror = function () { reject(reader.error || new Error('读取失败')); };
      reader.readAsText(file, 'utf-8');
    });
  }

  // ── 事件绑定 ──
  function bindEvents() {
    $('serviceSelect').addEventListener('change', onServiceChange);
    $('testBtn').addEventListener('click', function () {
      var btn = $('testBtn');
      if (btn.disabled) return;
      btn.disabled = true;
      btn.textContent = '测试中';
      saveConfigNow();
      api('/api/test', { method: 'POST', body: { service: $('serviceSelect').value, envs: currentEnvs() } })
        .then(function (res) {
          showDialog(res.ok ? '连接成功' : '连接失败', res.msg || '');
        })
        .catch(function (e) { showDialog('连接失败', String(e)); })
        .then(function () { btn.disabled = false; btn.textContent = '测试'; });
    });

    $('pageSelect').addEventListener('change', function () {
      $('customPages').hidden = this.value !== '自定义';
      saveConfigDebounced();
    });
    $('chunkEnabled').addEventListener('change', function () {
      $('chunkSize').disabled = !this.checked;
      $('chunkDelay').disabled = !this.checked;
      saveConfigDebounced();
    });
    $('advCheck').addEventListener('change', function () {
      $('advBody').hidden = !this.checked;
      $('advGroup').classList.toggle('collapsed', !this.checked);
    });

    ['langFrom', 'langTo', 'threads', 'chunkSize', 'chunkDelay',
      'skipFonts', 'ignoreCache', 'autoGlossary', 'autoOpen', 'scanMode', 'ocrMode',
      'translateTables', 'translateFigures', 'vfont', 'prompt', 'glossary', 'customPages'
    ].forEach(function (id) {
      $(id).addEventListener('change', saveConfigDebounced);
    });

    $('clearCacheBtn').addEventListener('click', function () {
      if (state.busy) { showDialog('提示', '正在翻译中，请等结束后再清空缓存'); return; }
      api('/api/clear-cache', { method: 'POST', body: {} }).then(function (res) {
        if (res.ok) {
          $('ignoreCache').checked = false;
          saveConfigDebounced();
          showDialog('缓存已清空', '下次翻译会重新调用翻译接口。');
        } else {
          showDialog('清空失败', res.error || '未知错误');
        }
      }).catch(function (e) { showDialog('清空失败', String(e)); });
    });

    $('promptImportBtn').addEventListener('click', function () { $('promptFileInput').click(); });
    $('promptFileInput').addEventListener('change', function () {
      var f = this.files[0];
      this.value = '';
      if (!f) return;
      readTextFile(f).then(function (text) {
        $('prompt').value = text;
        saveConfigNow();
      }).catch(function (e) { showDialog('导入失败', String(e)); });
    });
    $('promptExportBtn').addEventListener('click', function () {
      downloadText('prompt.txt', $('prompt').value);
    });

    $('glossaryImportBtn').addEventListener('click', function () { $('glossaryFileInput').click(); });
    $('glossaryFileInput').addEventListener('change', function () {
      var f = this.files[0];
      this.value = '';
      if (!f) return;
      readTextFile(f).then(function (text) {
        var lines = [];
        text.replace(/^\uFEFF/, '').split(/\r?\n/).forEach(function (raw) {
          var line = raw.trim();
          if (!line || line.charAt(0) === '#') return;
          if (line.indexOf('=') < 0) {
            var seps = ['\t', ','];
            for (var i = 0; i < seps.length; i++) {
              if (line.indexOf(seps[i]) >= 0) {
                var idx = line.indexOf(seps[i]);
                line = line.slice(0, idx).trim() + '=' + line.slice(idx + 1).trim();
                break;
              }
            }
          }
          lines.push(line);
        });
        $('glossary').value = lines.join('\n');
        saveConfigNow();
      }).catch(function (e) { showDialog('导入失败', String(e)); });
    });
    $('glossaryExportBtn').addEventListener('click', function () {
      downloadText('glossary.txt', $('glossary').value);
    });

    // 底部操作
    $('translateBtn').addEventListener('click', function () { startTranslation(); });
    $('previewFirstBtn').addEventListener('click', previewFirstPage);
    $('cancelBtn').addEventListener('click', cancelTranslation);
    $('openOutputBtn').addEventListener('click', openOutput);
    $('openFolderBtn').addEventListener('click', function () {
      api('/api/open-folder', { method: 'POST', body: {} }).then(function (res) {
        if (!res.ok) showDialog('提示', res.error || '无法打开文件夹');
      }).catch(function () {});
    });
    $('themeBtn').addEventListener('click', function () {
      applyTheme(!state.dark);
      saveConfigNow();
    });
    $('quitBtn').addEventListener('click', function () {
      api('/api/quit', { method: 'POST', body: {} }).catch(function () {}).then(function () {
        showDialog('已退出', '本地服务已关闭，可以直接关闭这个页面。');
      });
    });

    // 预览工具条
    $('prevBtn').addEventListener('click', function () { goToPage(state.currentPage - 1); });
    $('nextBtn').addEventListener('click', function () { goToPage(state.currentPage + 1); });
    $('pageInput').addEventListener('change', function () {
      var v = parseInt(this.value, 10);
      if (isNaN(v)) { this.value = String(state.currentPage); return; }
      goToPage(v);
    });
    $('zoomInBtn').addEventListener('click', function () { setZoom(state.zoom * 1.15); });
    $('zoomOutBtn').addEventListener('click', function () { setZoom(state.zoom / 1.15); });
    $('fitBtn').addEventListener('click', fitWidth);
    $('thumbsBtn').addEventListener('click', toggleThumbs);
    $('fullscreenBtn').addEventListener('click', toggleFullscreen);
    document.addEventListener('fullscreenchange', function () {
      if (!document.fullscreenElement && state.fullscreen) {
        state.fullscreen = false;
        document.body.classList.remove('preview-full');
        $('fullscreenBtn').textContent = '全屏';
      }
    });

    var scrollRaf = null;
    $('previewScroll').addEventListener('scroll', function () {
      if (scrollRaf) return;
      scrollRaf = requestAnimationFrame(function () {
        scrollRaf = null;
        updateCurrentFromScroll();
      });
    });

    $('dialogOk').addEventListener('click', closeDialog);

    // 拖拽：只允许把单个 PDF 拖进右侧预览区
    var right = $('rightPanel');
    var dragDepth = 0;
    function hasFiles(e) {
      return !!(e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') >= 0);
    }
    right.addEventListener('dragenter', function (e) {
      if (!hasFiles(e)) return;
      e.preventDefault();
      dragDepth++;
      right.classList.add('dragover');
      $('dropMask').hidden = false;
    });
    right.addEventListener('dragover', function (e) {
      if (!hasFiles(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'copy';
    });
    right.addEventListener('dragleave', function (e) {
      if (!hasFiles(e)) return;
      e.preventDefault();
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) {
        right.classList.remove('dragover');
        $('dropMask').hidden = true;
      }
    });
    right.addEventListener('drop', function (e) {
      e.preventDefault();
      e.stopPropagation();
      dragDepth = 0;
      right.classList.remove('dragover');
      $('dropMask').hidden = true;
      handleDroppedFiles(e.dataTransfer && e.dataTransfer.files);
    });
    window.addEventListener('dragover', function (e) { e.preventDefault(); });
    window.addEventListener('drop', function (e) {
      e.preventDefault();
      dragDepth = 0;
      right.classList.remove('dragover');
      $('dropMask').hidden = true;
      if (!right.contains(e.target)) {
        showDialog('提示', '请将单个 PDF 拖到右侧预览区');
      }
    });
  }

  // ── 启动 ──
  function init() {
    bindEvents();
    Promise.all([api('/api/meta'), api('/api/config')]).then(function (arr) {
      var meta = arr[0], cfgRes = arr[1];
      state.meta = meta;
      state.cfg = cfgRes.config || {};
      state.apiValues = Object.assign({}, state.cfg.api || {});
      document.title = meta.app.title || 'pdf2zh';

      populateSelect($('serviceSelect'), Object.keys(meta.services));
      populateSelect($('langFrom'), meta.langs);
      populateSelect($('langTo'), meta.langs);
      populateSelect($('pageSelect'), meta.pageOptions);

      applyConfig(state.cfg);
      $('advBody').hidden = true;
      $('advGroup').classList.add('collapsed');
      $('advCheck').checked = false;
      setDocControls(false);
      buildApiInputs($('serviceSelect').value);

      pollState();
      setInterval(pollState, 700);
    }).catch(function (e) {
      showDialog('加载失败', '无法连接本地服务：' + e);
    });
  }

  init();
})();
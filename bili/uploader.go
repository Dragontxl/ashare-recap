package main

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/go-rod/rod"
	"github.com/go-rod/rod/lib/input"
	"github.com/go-rod/rod/lib/launcher"
	"github.com/go-rod/rod/lib/proto"
)

// BilibiliUploader B站上传器
type BilibiliUploader struct {
	browser     *rod.Browser
	page        *rod.Page
	launcher    *launcher.Launcher
	userDataDir string
	videoPath   string
	coverPath   string
	homeURL     string
	uploadURL   string
	Headless    bool // 无头模式（CI）：true 时不弹窗、用预置 Cookie
	logFn       func(level, msg string)

	Title         string
	Tags          []string
	Description   string
	Visibility    string
	AIDeclaration bool
	District      string
}

func cleanupChromeProcesses() {
	cmd := exec.Command("taskkill", "/F", "/IM", "chrome.exe")
	err := cmd.Run()
	if err != nil {
		if !strings.Contains(err.Error(), "找不到文件") && !strings.Contains(err.Error(), "没有运行") {
			fmt.Printf("⚠️ 清理Chrome进程时出错: %v\n", err)
		}
	} else {
		time.Sleep(1 * time.Second)
	}
}

func (u *BilibiliUploader) initBrowser() error {
	cleanupChromeProcesses()

	u.launcher = launcher.New().
		UserDataDir(u.userDataDir).
		Headless(u.Headless).
		NoSandbox(true).
		Leakless(false)

	u.launcher.Set("disable-gpu", "")
	u.launcher.Set("no-first-run", "")
	u.launcher.Set("no-default-browser-check", "")
	u.launcher.Set("start-maximized", "")
	u.launcher.Set("disable-background-networking", "")
	u.launcher.Set("disable-popup-blocking", "")

	if bin := os.Getenv("CHROME_BIN"); bin != "" {
		u.launcher = u.launcher.Bin(bin)
	} else if path, ok := launcher.LookPath(); ok {
		u.launcher = u.launcher.Bin(path)
	}

	url := u.launcher.MustLaunch()

	u.browser = rod.New().ControlURL(url).SlowMotion(100 * time.Millisecond).MustConnect()
	u.page = u.browser.MustPage()
	// 注意：不再设置全局 page.Timeout，否则所有操作共享一个 30s deadline，
	// 长流程累积后全部 Eval 都报 context deadline exceeded。
	u.page.MustSetViewport(1920, 1080, 1, false)
	_, _ = u.page.Eval(`Object.defineProperty(navigator, 'webdriver', {get: () => undefined})`)

	return nil
}

func (u *BilibiliUploader) checkLoginStatus() bool {
	u.page.MustNavigate(u.homeURL)
	u.page.MustWaitLoad()
	time.Sleep(3 * time.Second)

	if u.isLoggedIn() {
		return true
	}

	u.logFn("INFO", "⏳ 未检测到登录状态，正在跳转到登录页面...")
	u.page.MustNavigate("https://passport.bilibili.com/login")
	u.page.MustWaitLoad()
	time.Sleep(2 * time.Second)

	u.logFn("INFO", "⏳ 等待用户登录（30秒）...")

	for i := 0; i < 30; i++ {
		time.Sleep(1 * time.Second)
		if u.isLoggedIn() {
			u.logFn("INFO", "✅ 用户已登录")
			return true
		}
		if (i+1)%5 == 0 {
			u.logFn("INFO", fmt.Sprintf("⏳ 等待登录中...剩余%d秒", 30-i-1))
		}
	}

	u.logFn("WARN", "⏰ 等待超时，用户仍未登录")
	return false
}

func (u *BilibiliUploader) isLoggedIn() bool {
	loginIndicators := []string{
		".header-avatar-wrap",
		".user-name",
		".avator",
		"img[class*='avatar']",
		".bili-avatar",
	}

	for _, indicator := range loginIndicators {
		has, _, err := u.page.Has(indicator)
		if err == nil && has {
			return true
		}
	}

	currentURL := u.page.MustInfo().URL
	if !strings.Contains(strings.ToLower(currentURL), "login") {
		has, _, err := u.page.Has(".login-btn, .header-login-entry")
		if err == nil && has {
			return false
		}
		return true
	}

	return false
}

func (u *BilibiliUploader) closeNotificationDialog() {
	maxRetries := 2
	retryDelay := 500 * time.Millisecond

	for retry := 0; retry < maxRetries; retry++ {
		closeButtonSelectors := []string{
			`.bcc-dialog__close`,
			`//button[text()="知道了"]`,
			`.bcc-dialog__footer .bcc-button`,
			`.forbid.btn`,
		}

		var closeButton *rod.Element
		for _, selector := range closeButtonSelectors {
			var has bool
			var elem *rod.Element
			var err error

			if strings.HasPrefix(selector, "//") {
				has, elem, err = u.page.HasX(selector)
			} else {
				has, elem, err = u.page.Has(selector)
			}

			if err == nil && has {
				closeButton = elem
				break
			}
		}

		if closeButton != nil {
			go func() {
				defer func() { recover() }()
				closeButton.MustClick()
				time.Sleep(1 * time.Second)
			}()
			time.Sleep(2 * time.Second)
			return
		}

		if retry < maxRetries-1 {
			time.Sleep(retryDelay)
		}
	}
}

func (u *BilibiliUploader) findVideoUploadInput() *rod.Element {
	selectors := []string{
		`input[type="file"][accept*="mp4"]`,
		`input[type="file"][accept*="video"]`,
		`input[type="file"].upload-input`,
		`.upload-area input[type="file"]`,
		`.upload-wrap input[type="file"]`,
		`.bili-uploader-input`,
		`input[accept*="video/mp4"]`,
		`input[accept*="video/*"]`,
	}

	for _, selector := range selectors {
		has, elem, err := u.page.Has(selector)
		if err == nil && has {
			fmt.Printf("[BILI] 找到视频上传 input: %s\n", selector)
			return elem
		}
	}

	elems, err := u.page.Elements(`input[type="file"]`)
	if err == nil && len(elems) > 0 {
		fmt.Printf("[BILI] 找到 %d 个 file input，使用第一个\n", len(elems))
		return elems[0]
	}

	fmt.Println("[BILI] ⚠️ 未找到任何文件上传 input")
	return nil
}

func (u *BilibiliUploader) uploadVideoFile() error {
	time.Sleep(5 * time.Second)

	absVideoPath, err := filepath.Abs(u.videoPath)
	if err != nil {
		return fmt.Errorf("获取视频文件绝对路径失败: %v", err)
	}
	if fi, statErr := os.Stat(absVideoPath); statErr == nil {
		fmt.Printf("[BILI] 视频文件: %s (%.1f MB)\n", absVideoPath, float64(fi.Size())/1024/1024)
	}

	// 确保视频文件存在
	if _, err := os.Stat(absVideoPath); os.IsNotExist(err) {
		return fmt.Errorf("视频文件不存在: %s", absVideoPath)
	}

	// 直接通过 CDP 设置文件到 input，然后用 page 的方式触发
	videoInput := u.findVideoUploadInput()
	if videoInput != nil {
		fmt.Println("[BILI] 使用原生 input + dispatchEvent 方式上传")

		// 确保 input 可见
		_, _ = videoInput.Eval(`() => {
			this.style.display = 'block';
			this.style.visibility = 'visible';
			this.style.opacity = '1';
			this.style.position = 'fixed';
			this.style.top = '0';
			this.style.left = '0';
			this.style.width = '200px';
			this.style.height = '50px';
			this.style.zIndex = '99999';
		}`)
		time.Sleep(500 * time.Millisecond)

		// SetFiles + 多种事件触发
		_ = videoInput.SetFiles([]string{absVideoPath})
		fmt.Println("[BILI] SetFiles 已调用")

		// 触发多种事件确保 B站 JS 捕获
		_, _ = videoInput.Eval(`() => {
			// 原生事件
			this.dispatchEvent(new Event('change', { bubbles: true }));
			this.dispatchEvent(new Event('input', { bubbles: true }));

			// React synthetic event（B站前端用 React）
			const reactPropsKey = Object.keys(this).find(k => k.startsWith('__reactProps$'));
			if (reactPropsKey && this[reactPropsKey] && this[reactPropsKey].onChange) {
				const nativeInputValueSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
				this[reactPropsKey].onChange({
					target: this,
					currentTarget: this,
					preventDefault: () => {},
					stopPropagation: () => {},
					nativeEvent: new Event('change'),
					persist: () => {},
					type: 'change'
				});
			}

			// 也尝试触发 React 内部的事件处理
			const reactInternalKey = Object.keys(this).find(k => k.startsWith('__reactInternalInstance$') || k.startsWith('__reactFiber$'));
			if (reactInternalKey) {
				let fiber = this[reactInternalKey];
				while (fiber) {
					if (fiber.memoizedProps && fiber.memoizedProps.onChange) {
						fiber.memoizedProps.onChange({ target: this, currentTarget: this });
						break;
					}
					fiber = fiber.return;
				}
			}
		}`)
		fmt.Println("[BILI] 已触发 change/input/React onChange 事件")
	} else {
		fmt.Println("[BILI] ⚠️ 未找到原生 input")
	}

	// 等待上传处理
	fmt.Println("[BILI] 等待上传处理...")
	time.Sleep(10 * time.Second)

	// 诊断
	filesInfo, _ := u.page.Eval(`() => {
		const inputs = document.querySelectorAll('input[type="file"]');
		let r = '';
		inputs.forEach((inp, i) => {
			r += '#' + i + ':files=' + (inp.files ? inp.files.length : '?');
			if (inp.files && inp.files.length > 0) r += ',name=' + inp.files[0].name;
			r += '; ';
		});
		return r || 'none';
	}`)
	if filesInfo != nil {
		fmt.Printf("[BILI] input 状态: %s\n", filesInfo.Value.Str())
	}

	curURL, _ := u.page.Eval(`() => window.location.href`)
	if curURL != nil {
		fmt.Printf("[BILI] 页面: %s\n", curURL.Value.Str())
	}

	// 等待上传完成（最多 5 分钟）
	fmt.Println("[BILI] 等待上传完成（最多 5 分钟）...")
	maxWait := 300 * time.Second
	startTime := time.Now()
	for time.Since(startTime) < maxWait {
		elapsed := time.Since(startTime).Seconds()
		if int(elapsed)%15 == 0 && int(elapsed) > 0 {
			// 每 15 秒打印一次状态
			pageText, _ := u.page.Eval(`() => {
				const t = document.body.innerText;
				return t.length > 300 ? t.substring(0, 300) : t;
			}`)
			if pageText != nil {
				fmt.Printf("[BILI] [%ds] 页面: %s\n", int(elapsed), pageText.Value.Str())
			}
		}

		// 检查是否跳转到了编辑页面
		if curURL2, err2 := u.page.Eval(`() => window.location.href`); err2 == nil {
			url := curURL2.Value.Str()
			if strings.Contains(url, "/platform/edit") || strings.Contains(url, "/video/manage") {
				fmt.Printf("[BILI] ✅ 已跳转到: %s\n", url)
				return nil
			}
		}

		// 检查页面是否包含编辑表单（上传成功的标志）
		pageText, _ := u.page.Eval(`() => document.body.innerText`)
		if pageText != nil {
			text := pageText.Value.Str()
			if strings.Contains(text, "上传失败") || strings.Contains(text, "上传出错") {
				return fmt.Errorf("页面显示上传失败")
			}
			// 上传成功且表单就绪的标志：标题输入框真正出现（用 JS 检测，Rod Has 不可靠）
			ready, _ := u.page.Eval(`() => !!document.querySelector('input[placeholder*="稿标题"], input[placeholder*="请输入标题"], input[placeholder*="标题"]')`)
			if ready != nil && ready.Value.Bool() {
				fmt.Println("[BILI] ✅ 表单就绪，上传成功")
				return nil
			}
		}

		time.Sleep(3 * time.Second)
	}

	// 超时前最后一次诊断
	pageText, _ := u.page.Eval(`() => document.body.innerText`)
	if pageText != nil {
		text := pageText.Value.Str()
		if len(text) > 500 {
			text = text[:500]
		}
		fmt.Printf("[BILI] 超时，最终页面文本: %s\n", text)
	}
	return fmt.Errorf("上传超时（5分钟）")
}

// ---------- 封面上传 ----------
//
// B站上传页改过版：
//   旧版 UI：封面区有 span.add-text「添加封面」按钮，点它进上传弹窗，弹窗内自带 image file input。
//   新版 UI：封面区直接显示「系统默认选中第一张为封面，以下为更多封面推荐」的帧缩略图，没有「添加封面」按钮；
//     要点封面预览图（或弹窗内的「点击上传封面」）才会出现 image file input。
// 两套 UI 都在这里兜住；任一步失败都会把封面区 DOM 传到 R2 的 w2v_debug/ 便于继续排查。

// biliPoint 页面上某个可见可点击元素的位置信息（来自页面内 JS 探测）。
type biliPoint struct {
	Status string  `json:"status"`
	Text   string  `json:"text"`
	Tag    string  `json:"tag"`
	Cls    string  `json:"cls"`
	Kind   string  `json:"kind"`
	X      float64 `json:"x"`
	Y      float64 `json:"y"`
	W      float64 `json:"w"`
	H      float64 `json:"h"`
}

// evalJSON 执行页面内 JS（要求返回字符串），失败返回 false。
func (u *BilibiliUploader) evalJSON(js string) (string, bool) {
	res, err := u.page.Timeout(15 * time.Second).Eval(js)
	if err != nil || res == nil {
		return "", false
	}
	return res.Value.Str(), true
}

// mouseClickPoint 在指定坐标点一下（带 200ms 停顿，避免 React 拿不到真实鼠标事件）。
func (u *BilibiliUploader) mouseClickPoint(x, y float64) {
	_ = u.page.Mouse.MoveTo(proto.Point{X: x, Y: y})
	time.Sleep(200 * time.Millisecond)
	_ = u.page.Mouse.Click(proto.InputMouseButtonLeft, 1)
}

// findClickableByText 返回页面上第一个可见、文本包含任一关键字的可点击元素（取面积最小的命中元素，
// 避免命中外层大容器）及其中心坐标。
func (u *BilibiliUploader) findClickableByText(keywords []string) (*biliPoint, bool) {
	kws, _ := json.Marshal(keywords)
	res, ok := u.evalJSON(fmt.Sprintf(`() => {
		var kws = %s;
		var cands = document.querySelectorAll('button, span, div, a, li, [role="button"]');
		var best = null, bestArea = 0;
		for (var el of cands) {
			var t = (el.textContent || '').trim();
			if (!t || t.length > 20) continue;
			if (el.offsetParent === null || el.offsetWidth === 0 || el.offsetHeight === 0) continue;
			var hit = false;
			for (var k of kws) { if (t.indexOf(k) !== -1) { hit = true; break; } }
			if (!hit) continue;
			var area = el.offsetWidth * el.offsetHeight;
			if (area <= 0) continue;
			if (best === null || area < bestArea) { best = el; bestArea = area; }
		}
		if (!best) return JSON.stringify({status: 'NO'});
		best.scrollIntoView({block: 'center'});
		var r = best.getBoundingClientRect();
		return JSON.stringify({
			status: 'FOUND', text: best.textContent.trim().substring(0, 20),
			tag: best.tagName, cls: (best.className || '').toString().substring(0, 60),
			x: r.x + r.width / 2, y: r.y + r.height / 2
		});
	}`, string(kws)))
	if !ok {
		return nil, false
	}
	var p biliPoint
	if json.Unmarshal([]byte(res), &p) != nil || p.Status != "FOUND" {
		return nil, false
	}
	return &p, true
}

// clickByText 点击文本命中关键字的元素，返回是否点到。
func (u *BilibiliUploader) clickByText(keyword string) bool {
	p, ok := u.findClickableByText([]string{keyword})
	if !ok {
		return false
	}
	fmt.Printf("[BILI] 点击元素: text=%q tag=%s cls=%q (%.0f, %.0f)\n", p.Text, p.Tag, p.Cls, p.X, p.Y)
	u.mouseClickPoint(p.X, p.Y)
	time.Sleep(1000 * time.Millisecond)
	return true
}

// coverSectionLocatorJS 返回「定位封面区容器 + 挑出当前封面预览元素」的 JS 片段（多处复用）。
// 新版封面区布局：顶部是「当前封面」大预览（可能是 <img>，也可能是 <video>/<canvas>/带 background-image 的 <div>），
// 下面是「系统默认选中第一张为封面…」文案 + 一行小缩略图。悬浮大预览会浮出「封面设置」按钮。
// 产出：csBox（封面区容器，供 DOM 取证用）、best（面积最大的可见封面候选 {el,kind,w,h,x,y,area}）、
//      __dbg（候选描述数组，打进 CI 日志便于排查）。
const coverSectionLocatorJS = `
		function __cvs(el){ try{ var r=el.getBoundingClientRect(); return {w:r.width,h:r.height,x:r.x,y:r.y}; }catch(e){ return {w:0,h:0,x:0,y:0}; } }
		function __hasBg(el){ try{ return (getComputedStyle(el).backgroundImage||'').indexOf('url(')===0; }catch(e){ return false; } }
		function __collect(scope){
			var out=[];
			var push=function(el,kind){
				var s=__cvs(el);
				if (s.w<40 || s.h<30 || s.w<1 || s.h<1) return;
				if (el.offsetParent===null) return;
				out.push({el:el, kind:kind, w:s.w, h:s.h, x:s.x, y:s.y, area:s.w*s.h});
			};
			if (scope.querySelectorAll){
				for (var n of scope.querySelectorAll('img,video,canvas,picture')) push(n, n.tagName.toLowerCase());
				for (var n of scope.querySelectorAll('div,section,span,p,a,button,li')){ if (__hasBg(n)) push(n, 'bg-'+n.tagName.toLowerCase()); }
			}
			if (scope.tagName && /^(IMG|VIDEO|CANVAS|PICTURE)$/i.test(scope.tagName)) push(scope, scope.tagName.toLowerCase());
			return out;
		}
		var csLab=null;
		for (var el of document.querySelectorAll('label, span, div, em, a')) {
			var t=(el.textContent||'').trim().replace(/^\s*\*+\s*/,'').trim();
			if (t==='封面' && el.offsetParent!==null && el.offsetWidth>0 && el.offsetWidth<200) { csLab=el; break; }
		}
		var csBox=null;
		if (csLab) {
			csBox=csLab;
			for (var i=0;i<14 && csBox && csBox.parentElement;i++){ csBox=csBox.parentElement; var s=__cvs(csBox); if (s.w>300 && s.h>150) break; }
		}
		var best=null, __dbg=[];
		if (csLab) {
			// 逐级向上找，直到某一层里出现面积足够大（>=8000，排除小缩略图）的封面候选
			var anc=csLab;
			for (var i=0;i<14 && anc;i++){
				var b=null;
				for (var c of __collect(anc)){ if (c.area>=8000 && (!b || c.area>b.area)) b=c; }
				if (b){ best=b; break; }
				anc=anc.parentElement;
			}
		}
		if (csBox){ for (var c of __collect(csBox)){ __dbg.push(c.kind+'@'+Math.round(c.w)+'x'+Math.round(c.h)); if (__dbg.length>=12) break; } }
`

// openCoverModal 打开封面上传弹窗，返回（是否成功，命中的入口描述）。
func (u *BilibiliUploader) openCoverModal() (bool, string) {
	// ① 旧版：封面区有「添加封面」按钮，点它即进上传弹窗
	p, ok := u.findClickableByText([]string{"添加封面", "添加主封面"})
	if ok {
		fmt.Printf("[BILI] [步骤0] 点击旧版「添加封面」按钮 (%.0f, %.0f)\n", p.X, p.Y)
		u.mouseClickPoint(p.X, p.Y)
		time.Sleep(3 * time.Second)
		u.takeScreenshot("cover_01_after_click_add")
		return true, "旧版「添加封面」按钮"
	}

	// ② 新版：封面区自动用视频首帧填充，鼠标悬浮在封面上才显示「封面设置」按钮。
	//    大预览可能不是 <img>（可能是 <video>/<canvas>/带背景图 div），统一收集候选按面积挑最大者；
	//    轮询几次等封面区渲染完（封面大图可能延迟加载），再悬浮它点「封面设置」。
	var pv biliPoint
	previewFound := false
	for attempt := 0; attempt < 5; attempt++ {
		js := fmt.Sprintf(`() => {
			%s
			if (!best) return JSON.stringify({status:'NO_PREVIEW', candidates:__dbg});
			var r=best.el.getBoundingClientRect();
			best.el.scrollIntoView({block:'center'});
			var r2=best.el.getBoundingClientRect();
			return JSON.stringify({status:'FOUND', kind:best.kind, w:Math.round(r2.width), h:Math.round(r2.height), x:r2.x+r2.width/2, y:r2.y+r2.height/2, candidates:__dbg});
		}`, coverSectionLocatorJS)
		res, ok2 := u.evalJSON(js)
		if ok2 {
			fmt.Printf("[BILI] 封面预览图定位(第%d次): %s\n", attempt+1, res)
			if json.Unmarshal([]byte(res), &pv) == nil && pv.Status == "FOUND" {
				previewFound = true
				break
			}
		}
		if attempt < 4 {
			time.Sleep(3 * time.Second)
		}
	}
	if !previewFound {
		fmt.Println("[BILI] ⚠️ 封面区渲染后仍未定位到封面预览元素，跳过新版入口")
		return false, ""
	}
	fmt.Printf("[BILI] [步骤0] 新版封面区，悬浮封面预览 (%s %.0fx%.0f @ %.0f,%.0f)...\n", pv.Kind, pv.W, pv.H, pv.X, pv.Y)
	_ = u.page.Mouse.MoveTo(proto.Point{X: pv.X, Y: pv.Y})
	time.Sleep(1800 * time.Millisecond)
	u.takeScreenshot("cover_00_hover_preview")

	// 悬浮后出现「封面设置」按钮（用户实测：只有悬浮才显示）；重试几次等它浮出
	for try := 0; try < 3; try++ {
		if p, ok := u.findClickableByText([]string{"封面设置"}); ok {
			fmt.Printf("[BILI] [步骤0] 点击「封面设置」(%.0f, %.0f)\n", p.X, p.Y)
			u.mouseClickPoint(p.X, p.Y)
			time.Sleep(3 * time.Second)
			u.takeScreenshot("cover_01_after_click_settings")
			return true, "新版「封面设置」按钮"
		}
		fmt.Printf("[BILI] ⚠️ 悬浮后第%d次未出现「封面设置」，重新悬浮...\n", try+1)
		_ = u.page.Mouse.MoveTo(proto.Point{X: pv.X, Y: pv.Y})
		time.Sleep(1200 * time.Millisecond)
	}
	// 兜底：悬浮没出按钮，直接点预览图（部分布局点击即打开上传弹窗）
	fmt.Println("[BILI] ⚠️ 悬浮未见「封面设置」按钮，直接点击封面预览图兜底")
	u.mouseClickPoint(pv.X, pv.Y)
	time.Sleep(3 * time.Second)
	u.takeScreenshot("cover_01_after_click_preview")
	return true, "新版封面预览图（无封面设置按钮）"
}

// findCoverFileInputJS 在页面里找 accept 含 image 的 file input（优先弹窗内的），并把它显示出来。
const findCoverFileInputJS = `() => {
		var inputs = document.querySelectorAll('input[type="file"]');
		var fallback = null;
		for (var inp of inputs) {
			var acc = (inp.accept || '').toLowerCase();
			if (acc.indexOf('image') !== -1 || acc.indexOf('png') !== -1 || acc.indexOf('jpg') !== -1) {
				var p = inp.parentElement, inModal = false;
				for (var i = 0; i < 12 && p; i++) {
					var c = (p.className || '').toString();
					if (c.indexOf('modal') !== -1 || c.indexOf('dialog') !== -1 || c.indexOf('pop') !== -1 || c.indexOf('uploader') !== -1) { inModal = true; break; }
					p = p.parentElement;
				}
				if (fallback === null) fallback = inp;
				if (inModal) { inp.style.display = 'block'; inp.style.visibility = 'visible'; inp.style.opacity = '1';
					return JSON.stringify({status: 'FOUND', accept: inp.accept, inModal: true}); }
			}
		}
		if (fallback !== null) {
			fallback.style.display = 'block'; fallback.style.visibility = 'visible'; fallback.style.opacity = '1';
			return JSON.stringify({status: 'FOUND', accept: fallback.accept, inModal: false});
		}
		return JSON.stringify({status: 'NO_INPUT', count: inputs.length});
	}`

// setCoverFile 尝试把本地封面写进 image file input。若页面还没有 image input（新版需要先点
// 「点击上传封面」），会依次尝试这些入口文案后重试。
func (u *BilibiliUploader) setCoverFile() bool {
	// 新版封面弹窗的上传入口文案（前端 i18n: clickUploadCover = "点击上传封面"）
	triggers := []string{"点击上传封面", "上传封面", "本地上传", "选择本地封面", "更换封面"}
	for i := 0; i <= len(triggers); i++ {
		if u.trySetCoverFile() {
			return true
		}
		if i < len(triggers) {
			fmt.Printf("[BILI] [步骤1] 未找到 image file input，尝试入口「%s」...\n", triggers[i])
			u.clickByText(triggers[i])
			time.Sleep(2 * time.Second)
			u.takeScreenshot(fmt.Sprintf("cover_01b_after_try_%d", i))
		}
	}
	return false
}

// trySetCoverFile 找到 image file input 并 SetFiles；成功返回 true。
func (u *BilibiliUploader) trySetCoverFile() bool {
	res, ok := u.evalJSON(findCoverFileInputJS)
	if !ok {
		return false
	}
	fmt.Printf("[BILI] 封面 file input: %s\n", res)
	if !strings.Contains(res, "FOUND") {
		return false
	}

	fileInputs, _ := u.page.Elements(`input[type="file"]`)
	var coverInput *rod.Element
	for _, inp := range fileInputs {
		acc, _ := inp.Attribute("accept")
		if acc != nil && strings.Contains(strings.ToLower(*acc), "image") {
			coverInput = inp
			break
		}
	}
	if coverInput == nil && len(fileInputs) > 1 {
		coverInput = fileInputs[1]
	}
	if coverInput == nil {
		return false
	}
	if err := coverInput.SetFiles([]string{u.coverPath}); err != nil {
		fmt.Printf("[BILI] ⚠️ 封面 SetFiles 失败: %v\n", err)
		return false
	}
	fmt.Println("[BILI] [步骤2] 封面文件已设置，等待上传处理...")
	time.Sleep(5 * time.Second)
	u.takeScreenshot("cover_02_after_upload")
	return true
}

// uploadCover 上传自定义封面（按指数涨跌选定）。
func (u *BilibiliUploader) uploadCover() {
	if u.coverPath == "" {
		fmt.Println("[BILI] 封面路径为空，跳过")
		return
	}
	if _, err := os.Stat(u.coverPath); os.IsNotExist(err) {
		fmt.Printf("[BILI] ⚠️ 封面文件不存在: %s\n", u.coverPath)
		return
	}
	fmt.Printf("[BILI] 封面文件: %s\n", u.coverPath)

	if opened, how := u.openCoverModal(); !opened {
		fmt.Println("[BILI] ⚠️ 未找到封面上传入口，跳过封面上传")
		u.dumpCoverDiag("no-entry")
		return
	} else {
		fmt.Printf("[BILI] [步骤0] 封面弹窗入口命中: %s\n", how)
	}

	if !u.setCoverFile() {
		fmt.Println("[BILI] ⚠️ 无法设置封面文件（新旧 UI 入口都未命中）")
		u.dumpCoverDiag("no-image-input")
		return
	}

	// 步骤2.5：B站新封面编辑器默认预选一个模版（实测预选「最强拉麦《躲汉子》」），
	// 直接点「完成」会把模版文字叠加到封面（4:3 和 16:9 都被污染）。
	// 上传自定义封面后必须点左侧「无模版」卡片，取消模版叠加。
	if u.clickByText("无模版") {
		fmt.Println("[BILI] [步骤2.5] 已点击「无模版」，取消模版叠加")
	} else {
		fmt.Println("[BILI] [步骤2.5] ⚠️ 未找到「无模版」卡片（可能旧版UI或无预选模版），继续")
	}
	time.Sleep(1 * time.Second)
	u.takeScreenshot("cover_02b_after_no_template")

	// 步骤3：勾选「双比例同步改动」（新旧 UI 的裁剪弹窗都有这一项）
	if res, ok := u.evalJSON(`() => {
		var labels = document.querySelectorAll('label.sync-checkbox, .sync-checkbox-wrapper label, label.bcc-checkbox');
		for (var lab of labels) {
			if (lab.offsetParent !== null && lab.offsetWidth > 0) {
				lab.scrollIntoView({block: 'center'});
				var rect = lab.getBoundingClientRect();
				return JSON.stringify({
					status: 'FOUND',
					checked: (lab.className||'').indexOf('bcc-checkbox-checked') !== -1,
					className: lab.className,
					x: rect.x + rect.width / 2, y: rect.y + rect.height / 2
				});
			}
		}
		return JSON.stringify({status: 'NO_LABEL'});
	}`); ok {
		var sync biliPoint
		if json.Unmarshal([]byte(res), &sync) == nil && sync.Status == "FOUND" {
			checked := strings.Contains(res, `"checked":true`)
			fmt.Printf("[BILI] 双比例同步复选框: checked=%v\n", checked)
			if !checked {
				fmt.Printf("[BILI] [步骤3] 勾选双比例同步改动 (%.0f, %.0f)...\n", sync.X, sync.Y)
				u.mouseClickPoint(sync.X, sync.Y)
				time.Sleep(1 * time.Second)
			} else {
				fmt.Println("[BILI] [步骤3] 双比例同步已勾选，跳过")
			}
		} else {
			fmt.Println("[BILI] ⚠️ 未找到双比例同步复选框")
		}
	}
	u.takeScreenshot("cover_03_after_sync_check")

	// 步骤4：点「完成」关闭裁剪弹窗
	// ⚠️ 不能用 findClickableByText(["完成","保存"])——它取「面积最小」的含"完成"文本元素，
	// 会命中弹窗左侧模版区的小元素（实测命中 (611,239)，点到「推荐」标签页，自动应用了「躲汉子」模版）。
	// 必须定位「完成」大按钮（面积最大 + 文本含"完成"）。
	if p, ok := u.findDoneButton(); ok {
		fmt.Printf("[BILI] [步骤4] 点击完成按钮 (%.0f, %.0f)\n", p.X, p.Y)
		u.mouseClickPoint(p.X, p.Y)
		time.Sleep(3 * time.Second)
		u.takeScreenshot("cover_04_after_complete")
	} else {
		fmt.Println("[BILI] ⚠️ 未找到完成按钮，按ESC关闭")
		_ = u.page.Keyboard.Press(input.Escape)
		time.Sleep(1 * time.Second)
	}

	// 步骤5：校验封面区状态；发现报错就留证
	if res, ok := u.evalJSON(fmt.Sprintf(`() => {
		%s
		var imgs = [];
		if (csBox) {
			for (var im of csBox.querySelectorAll('img')) {
				var r = im.getBoundingClientRect();
				if (r.width > 100) imgs.push((im.src || '').slice(0, 90));
			}
		}
		var errs = [];
		for (var m of document.querySelectorAll('.bcc-message, [class*="toast"], [class*="Toast"], [class*="notice"]')) {
			var t = (m.textContent || '').trim();
			if (t && t.length < 80 && /(失败|不能|不支持|超过|错误)/.test(t)) errs.push(t);
		}
		return JSON.stringify({coverImgs: imgs, errors: errs});
	}`, coverSectionLocatorJS)); ok {
		fmt.Printf("[BILI] 封面校验: %s\n", res)
		if !strings.Contains(res, `"errors":[]`) {
			u.dumpCoverDiag("after-complete")
		}
	}
}

// findDoneButton 定位封面弹窗右下角的「完成」大按钮。
// ⚠️ 不能用 findClickableByText（它取「面积最小」的含关键字元素，实测命中 (611,239) 的模版卡片，
// 该卡片文本含"完成"且会应用「躲汉子」模版）。这里改为：文本长度<=4 且含"完成"/"保存"、可见、优先弹窗内、
// 同条件下取面积最大者（真按钮 > 小图标/小 span），彻底避开模版卡片（其文本长度>4 被排除）。
func (u *BilibiliUploader) findDoneButton() (*biliPoint, bool) {
	res, ok := u.evalJSON(`() => {
		var kws = ['完成', '保存'];
		var best = null, bestScore = -1;
		for (var el of document.querySelectorAll('button, div, span, a, [role="button"]')) {
			var t = (el.textContent || '').trim();
			if (!t || t.length > 4) continue;
			if (el.offsetParent === null || el.offsetWidth === 0 || el.offsetHeight === 0) continue;
			var hit = false;
			for (var k of kws) { if (t.indexOf(k) !== -1) { hit = true; break; } }
			if (!hit) continue;
			var inModal = false, p = el.parentElement;
			for (var i = 0; i < 14 && p; i++) {
				var c = (p.className || '').toString();
				if (/modal|dialog|Dialog|Modal|crop|Cover|cover/.test(c)) { inModal = true; break; }
				p = p.parentElement;
			}
			var area = el.offsetWidth * el.offsetHeight;
			// 精确等于「完成」「保存」的元素优先（避免命中文本为「取消完成」的容器），
			// 其次弹窗内，再按面积取大者。
			var exact = (t === '完成' || t === '保存') ? 1e12 : 0;
			var score = exact + (inModal ? 1e9 : 0) + area;
			if (score > bestScore) { bestScore = score; best = el; }
		}
		if (!best) return JSON.stringify({status: 'NO'});
		var r = best.getBoundingClientRect();
		return JSON.stringify({
			status: 'FOUND', text: best.textContent.trim().substring(0, 20),
			tag: best.tagName, cls: (best.className || '').toString().substring(0, 60),
			x: r.x + r.width / 2, y: r.y + r.height / 2, w: r.width, h: r.height
		});
	}`)
	if !ok {
		return nil, false
	}
	fmt.Printf("[BILI] 完成按钮定位: %s\n", res)
	var p biliPoint
	if json.Unmarshal([]byte(res), &p) != nil || p.Status != "FOUND" {
		return nil, false
	}
	return &p, true
}

// dumpCoverDiag 把当前上传页的封面区 + 弹层 DOM 抓下来传到 R2，便于排查封面上传失败。
func (u *BilibiliUploader) dumpCoverDiag(stage string) {
	res, err := u.page.Eval(fmt.Sprintf(`() => {
		var out = [];
		out.push('<!-- cover diag stage: %s url: ' + window.location.href + ' -->');
		%s
		if (csBox) { out.push('<!-- cover section -->\\n' + csBox.outerHTML); }
		else { out.push('<!-- cover section NOT FOUND（可能是旧版 UI，或页面还没渲染完成）-->'); }
		out.push('<!-- file inputs: ' + document.querySelectorAll('input[type="file"]').length + ' -->');
		for (var ov of document.querySelectorAll('.bcc-dialog,[class*="modal"],[class*="Modal"],[class*="dialog"],[class*="Dialog"],[role="dialog"]')) {
			if (ov.getBoundingClientRect().height > 100) {
				out.push('<!-- overlay ' + (ov.className || '').toString().substring(0, 80) + ' -->\\n' + ov.outerHTML);
			}
		}
		var s = out.join('\\n');
		return s.length > 400000 ? s.substring(0, 400000) : s;
	}`, stage, coverSectionLocatorJS))
	if err != nil || res == nil {
		fmt.Printf("[BILI] 封面诊断抓取失败: %v\n", err)
		return
	}
	body := res.Value.Str()
	if len(body) < 50 {
		fmt.Println("[BILI] 封面诊断内容为空，跳过上传")
		return
	}
	_ = os.WriteFile(fmt.Sprintf("cover_diag_%s.html", stage), []byte(body), 0644)
	fmt.Printf("[BILI] 封面诊断已保存到本地 cover_diag_%s.html（%d 字节）\n", stage, len(body))
}

func (u *BilibiliUploader) fillTitle() error {
	// 纯 JS：直接 el.value 赋值 + input/change 事件
	fmt.Println("[BILI] fillTitle 使用 JS 直接赋值方案")
	titleArg, _ := json.Marshal(u.Title)
	js := `() => {
		var sel = 'input[placeholder*="稿标题"], input[placeholder*="请输入标题"], input[placeholder*="标题"]';
		var el = document.querySelector(sel);
		if (!el) return 'NO_TITLE_INPUT';
		for (var i = 0; i < 30; i++) {
			if (el.offsetParent !== null && getComputedStyle(el).display !== 'none') break;
			var d = Date.now(); while (Date.now() - d < 500) {}
		}
		el.value = TITLE_PLACEHOLDER;
		el.dispatchEvent(new Event('input', { bubbles: true }));
		el.dispatchEvent(new Event('change', { bubbles: true }));
		return 'OK:' + el.value;
	}`
	js = strings.Replace(js, "TITLE_PLACEHOLDER", string(titleArg), 1)
	for attempt := 0; attempt < 5; attempt++ {
		if attempt > 0 {
			fmt.Printf("[BILI] fillTitle 第%d次重试...\n", attempt+1)
			time.Sleep(2 * time.Second)
		}
		p := u.page.Timeout(30 * time.Second)
		res, err := p.Eval(js)
		if err == nil && res != nil {
			val := res.Value.Str()
			fmt.Printf("[BILI] fillTitle JS: %s\n", val)
			if strings.HasPrefix(val, "OK:") {
				return nil
			}
		} else if err != nil {
			fmt.Printf("[BILI] fillTitle 出错: %v\n", err)
		}
	}
	u.dumpFormElements("标题")
	return fmt.Errorf("查找标题输入框失败")
}

// findTitleInput 查找标题输入框（多级 selector 兜底）。
func (u *BilibiliUploader) findTitleInput() *rod.Element {
	selectors := []string{
		`input[placeholder*="标题"]`,
		`input[placeholder*="请输入标题"]`,
		`textarea[placeholder*="标题"]`,
		`input[placeholder*="输入标题"]`,
		`//*[@id="video-up-app"]//input[contains(@placeholder,"标题")]`,
		`//*[@id="video-up-app"]//textarea[contains(@placeholder,"标题")]`,
		`//*[@id="video-up-app"]//*[contains(@class,"title")]//input`,
		`//*[@id="video-up-app"]//*[contains(@class,"title")]//textarea`,
	}

	for _, selector := range selectors {
		var has bool
		var elem *rod.Element
		var err error

		if strings.HasPrefix(selector, "//") {
			has, elem, err = u.page.HasX(selector)
		} else {
			has, elem, err = u.page.Has(selector)
		}

		if err == nil && has {
			return elem
		}
	}
	return nil
}

// findDescriptionArea 查找简介输入区（B站 简介是 contenteditable）。
func (u *BilibiliUploader) findDescriptionArea() *rod.Element {
	selectors := []string{
		`div[contenteditable="true"][placeholder*="简介"]`,
		`//*[@id="video-up-app"]//*[contains(@placeholder,"简介")]`,
		`//*[@id="video-up-app"]//*[contains(@class,"desc")]//*[@contenteditable="true"]`,
		`//*[@id="video-up-app"]//*[contains(@class,"bili-desc")]`,
		`//*[@id="video-up-app"]//*[contains(@class,"ql-editor")]`,
		`//*[@id="video-up-app"]//*[contains(@class,"rich-editor")]`,
	}

	for _, selector := range selectors {
		var has bool
		var elem *rod.Element
		var err error

		if strings.HasPrefix(selector, "//") {
			has, elem, err = u.page.HasX(selector)
		} else {
			has, elem, err = u.page.Has(selector)
		}

		if err == nil && has {
			return elem
		}
	}
	return nil
}

// dumpFormElements 当找不到表单元素时，dump 页面可编辑元素结构帮助排查。
func (u *BilibiliUploader) dumpFormElements(which string) {
	fmt.Printf("[BILI] ❌ 找不到[%s]元素，dump 页面表单结构:\n", which)
	res, _ := u.page.Eval(`() => {
		const els = document.querySelectorAll('input, textarea, [contenteditable="true"]');
		const lines = [];
		els.forEach((el, i) => {
			const ph = el.getAttribute('placeholder');
			const cls = el.getAttribute('class') || '';
			const id = el.id || '';
			lines.push('#' + i + ' <' + el.tagName.toLowerCase() + '> placeholder=' + (ph||'') + ' class=' + cls + ' id=' + id);
		});
		return lines.join('\n') || 'NO editable elements found';
	}`)
	if res != nil {
		fmt.Printf("[BILI] %s\n", res.Value.Str())
	}
}

func (u *BilibiliUploader) selectAIDeclaration() {
	// 全程用 JS 操作，避免 Rod MustClick 的 WaitStable 在 React 动画页面上无限挂起
	p := u.page.Timeout(15 * time.Second)

	// 滚动到创作声明区域
	has, _, _ := p.HasX(`//*[contains(text(), "创作声明")]`)
	if has {
		_, _ = p.Eval(`() => {
			var els = document.evaluate('//*[contains(text(),"创作声明")]', document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null);
			var el = els.singleNodeValue;
			if (el && el.scrollIntoView) el.scrollIntoView({ block: 'center' });
		}`)
		time.Sleep(1 * time.Second)
	}

	// 用 JS 点击下拉框 + 选择"含AI生成内容"
	res, err := p.Eval(`() => {
		var input = document.querySelector('input.bcc-select-input-inner[placeholder*="创作声明"]')
		         || document.querySelector('input[placeholder*="创作声明"]');
		if (!input) return 'NO_INPUT';
		input.click();
		input.focus();
		return 'CLICKED';
	}`)
	if err != nil || res == nil {
		fmt.Printf("[BILI] selectAIDeclaration: 点击下拉框失败: %v\n", err)
	} else {
		fmt.Printf("[BILI] selectAIDeclaration: %s\n", res.Value.Str())
	}
	time.Sleep(1 * time.Second)

	// 选择"含AI生成内容"
	res2, err2 := p.Eval(`() => {
		var spans = document.querySelectorAll('span');
		for (var i = 0; i < spans.length; i++) {
			if (spans[i].textContent && spans[i].textContent.indexOf('含AI生成内容') !== -1) {
				spans[i].click();
				return 'SELECTED';
			}
		}
		return 'NOT_FOUND';
	}`)
	if err2 != nil || res2 == nil {
		fmt.Printf("[BILI] selectAIDeclaration: 选择AI声明失败: %v\n", err2)
	} else {
		fmt.Printf("[BILI] selectAIDeclaration: %s\n", res2.Value.Str())
	}
	time.Sleep(1 * time.Second)
}

func (u *BilibiliUploader) selectDistrictNews() {
	// 全程用 JS 操作，避免 Rod MustClick 的 WaitStable 在 React 动画页面上无限挂起
	p := u.page.Timeout(15 * time.Second)

	// 滚动到分区区域
	has, _, _ := p.HasX(`//*[contains(text(), "分区")]`)
	if has {
		_, _ = p.Eval(`() => {
			var els = document.evaluate('//*[contains(text(),"分区")]', document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null);
			var el = els.singleNodeValue;
			if (el && el.scrollIntoView) el.scrollIntoView({ block: 'center' });
		}`)
		time.Sleep(1 * time.Second)
	}

	// 用 JS 检查当前分区，如果不是"资讯"则点击切换
	res, err := p.Eval(`() => {
		var ctrl = document.querySelector('div.select-controller');
		if (!ctrl) return 'NO_CONTROLLER';
		var cur = ctrl.querySelector('p.select-item-cont');
		if (cur && cur.textContent && cur.textContent.indexOf('资讯') !== -1) return 'ALREADY_NEWS';
		ctrl.click();
		return 'CLICKED';
	}`)
	if err != nil || res == nil {
		fmt.Printf("[BILI] selectDistrict: 检查/点击分区失败: %v\n", err)
	} else {
		fmt.Printf("[BILI] selectDistrict: %s\n", res.Value.Str())
		if res.Value.Str() == "ALREADY_NEWS" {
			return
		}
	}
	time.Sleep(1 * time.Second)

	// 选择"资讯"
	res2, err2 := p.Eval(`() => {
		var items = document.querySelectorAll('div[title="资讯"]');
		if (items.length > 0) {
			items[0].click();
			return 'SELECTED';
		}
		var ps = document.querySelectorAll('p');
		for (var i = 0; i < ps.length; i++) {
			if (ps[i].textContent === '资讯') {
				ps[i].click();
				return 'SELECTED_P';
			}
		}
		return 'NOT_FOUND';
	}`)
	if err2 != nil || res2 == nil {
		fmt.Printf("[BILI] selectDistrict: 选择资讯失败: %v\n", err2)
	} else {
		fmt.Printf("[BILI] selectDistrict: %s\n", res2.Value.Str())
	}
	time.Sleep(1 * time.Second)
}

func (u *BilibiliUploader) findTagInput() *rod.Element {
	tagInputSelectors := []string{
		`#tag-container input`,
		`.tag-input`,
		`input[placeholder*="标签"]`,
		`input[placeholder*="添加标签"]`,
		`//*[@id="video-up-app"]//input[contains(@placeholder,"标签")]`,
		`.tag-container input`,
		`//input[@class*="tag"]`,
		`//*[contains(@class,"tag")]//input`,
	}

	for _, selector := range tagInputSelectors {
		var has bool
		var elem *rod.Element
		var err error

		if strings.HasPrefix(selector, "//") {
			has, elem, err = u.page.HasX(selector)
		} else {
			has, elem, err = u.page.Has(selector)
		}

		if err == nil && has {
			return elem
		}
	}

	return nil
}

func (u *BilibiliUploader) fillTags() error {
	// 优先 Rod 原生 Element + Input（键盘输入触发 React onChange），每个标签输入后回车
	for attempt := 0; attempt < 3; attempt++ {
		if attempt > 0 {
			fmt.Printf("[BILI] fillTags Rod 第%d次重试...\n", attempt+1)
			time.Sleep(2 * time.Second)
		}
		p := u.page.Timeout(15 * time.Second)
		el, err := p.Element(`input[placeholder*="回车键Enter创建标签"]`)
		if err == nil && el != nil {
			_ = el.Focus()
			for _, tag := range u.Tags {
				_ = el.Input(tag)
				time.Sleep(500 * time.Millisecond)
				_ = u.page.Keyboard.Press(input.Enter)
				time.Sleep(500 * time.Millisecond)
			}
			fmt.Printf("[BILI] fillTags Rod Input 完成: %d tags\n", len(u.Tags))
			return nil
		}
		fmt.Printf("[BILI] fillTags Rod Element 失败: %v\n", err)
	}

	// 回退方案：JS execCommand + dispatch Enter
	fmt.Println("[BILI] fillTags 回退到 JS execCommand 方案")
	tagsArg := make([]string, 0)
	for _, t := range u.Tags {
		b, _ := json.Marshal(t)
		tagsArg = append(tagsArg, string(b))
	}
	js := `() => {
		var el = document.querySelector('input[placeholder*="标签"], input[placeholder*="添加标签"], input[placeholder*="请输入标签"], input[placeholder*="回车键Enter创建标签"]');
		if (!el) return 'NO_TAG_INPUT';
		el.focus();
		var tags = [` + strings.Join(tagsArg, ",") + `];
		for (var i = 0; i < tags.length; i++) {
			el.select();
			document.execCommand('insertText', false, tags[i]);
			el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
			el.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
		}
		return 'DONE:' + tags.length;
	}`

	for attempt := 0; attempt < 3; attempt++ {
		if attempt > 0 {
			fmt.Printf("[BILI] fillTags JS 第%d次重试...\n", attempt+1)
			time.Sleep(2 * time.Second)
		}
		p := u.page.Timeout(15 * time.Second)
		res, err := p.Eval(js)
		if err == nil && res != nil {
			val := res.Value.Str()
			fmt.Printf("[BILI] fillTags JS: %s\n", val)
			if strings.HasPrefix(val, "DONE:") {
				return nil
			}
		} else if err != nil {
			fmt.Printf("[BILI] fillTags JS 出错: %v\n", err)
		}
	}
	return fmt.Errorf("填写标签失败")
}

func (u *BilibiliUploader) fillDescription() error {
	// 简介是 contenteditable Quill 编辑器。优先 Rod Element + Input，回退到 JS
	for attempt := 0; attempt < 3; attempt++ {
		if attempt > 0 {
			fmt.Printf("[BILI] fillDescription Rod 第%d次重试...\n", attempt+1)
			time.Sleep(2 * time.Second)
		}
		p := u.page.Timeout(30 * time.Second)
		el, err := p.Element(`.ql-editor[contenteditable="true"]`)
		if err == nil && el != nil {
			_ = el.Focus()
			_ = el.Input(u.Description)
			fmt.Printf("[BILI] fillDescription Rod Input 完成\n")
			return nil
		}
		fmt.Printf("[BILI] fillDescription Rod Element 失败: %v\n", err)
	}

	// 回退方案：JS 直接赋值 + input 事件
	fmt.Println("[BILI] fillDescription 回退到 JS 方案")
	descArg, _ := json.Marshal(u.Description)
	js := `() => {
		var el = document.querySelector('.ql-editor[contenteditable="true"]');
		if (!el) return 'NO_DESC_EDITOR';
		el.focus();
		el.innerText = DESC_PLACEHOLDER;
		el.dispatchEvent(new Event('input', { bubbles: true }));
		return 'OK:' + el.innerText;
	}`
	js = strings.Replace(js, "DESC_PLACEHOLDER", string(descArg), 1)

	for attempt := 0; attempt < 3; attempt++ {
		if attempt > 0 {
			fmt.Printf("[BILI] fillDescription JS 第%d次重试...\n", attempt+1)
			time.Sleep(2 * time.Second)
		}
		p := u.page.Timeout(30 * time.Second)
		res, err := p.Eval(js)
		if err == nil && res != nil {
			val := res.Value.Str()
			fmt.Printf("[BILI] fillDescription JS: %s\n", val)
			if strings.HasPrefix(val, "OK:") {
				return nil
			}
		} else if err != nil {
			fmt.Printf("[BILI] fillDescription JS 出错: %v\n", err)
		}
	}
	u.dumpFormElements("简介")
	return fmt.Errorf("查找简介输入框失败")
}

func (u *BilibiliUploader) setVideoVisibility() {
	// B站默认可见性为"公开"，不需要点击"更多设置"
	// "更多设置"会打开 bcc-dialog 弹窗，遮挡投稿按钮导致提交失败
	if u.Visibility != "private" {
		fmt.Println("[BILI] 可见性默认公开，跳过设置")
		return
	}

	u.logFn("INFO", "🔍 开始查找更多设置按钮...")
	res, err := u.page.Timeout(10 * time.Second).Eval(`() => {
		const labels = document.querySelectorAll('span.label, div, span');
		for (let el of labels) {
			if (el.textContent && el.textContent.indexOf('更多设置') !== -1 && el.offsetParent !== null) {
				el.click();
				return 'CLICKED';
			}
		}
		return 'NOT_FOUND';
	}`)
	if err != nil || res == nil {
		u.logFn("WARN", fmt.Sprintf("⚠️ 更多设置按钮操作失败: %v", err))
	} else {
		fmt.Printf("[BILI] 更多设置: %s\n", res.Value.Str())
	}
	time.Sleep(2 * time.Second)

	u.logFn("INFO", "🔍 开始查找可见性选项...")
	target := "仅自己可见"
	js := fmt.Sprintf(`() => {
		const items = document.querySelectorAll('span, div, li, label, article');
		for (let el of items) {
			if (el.textContent && el.textContent.trim() === %q && el.offsetParent !== null && !el.querySelector('span,div,li,label')) {
				el.click();
				return 'CLICKED:' + el.textContent.trim();
			}
		}
		for (let el of items) {
			if (el.textContent && el.textContent.indexOf(%q) !== -1 && el.offsetParent !== null && el.textContent.length < 10) {
				el.click();
				return 'CLICKED_FUZZY:' + el.textContent.trim();
			}
		}
		return 'NOT_FOUND';
	}`, target, target)
	res2, err2 := u.page.Timeout(10 * time.Second).Eval(js)
	if err2 != nil || res2 == nil {
		u.logFn("WARN", fmt.Sprintf("⚠️ 可见性设置失败: %v", err2))
	} else {
		fmt.Printf("[BILI] 可见性 JS: %s\n", res2.Value.Str())
	}
	time.Sleep(1 * time.Second)
}

func (u *BilibiliUploader) submitVideo() error {
	u.logFn("INFO", "🔍 开始查找投稿按钮...")

	// 先关闭可能存在的弹窗（用 Mouse.Click，JS click 不能触发 React onClick）
	fmt.Println("[BILI] 检查并关闭已有弹窗...")
	u.handleConfirmDialog()
	time.Sleep(1 * time.Second)
	// 再检查一次，可能有多层弹窗
	u.handleConfirmDialog()
	time.Sleep(1 * time.Second)

	// 截图：提交前（确认弹窗已关闭）
	u.takeScreenshot("before_submit")

	// 用 JS 定位按钮元素，检查是否禁用
	infoRes, err := u.page.Timeout(10 * time.Second).Eval(`() => {
		var selectors = ['.submit-btn', '.submit-add', 'button.submit', '[class*="submit"]'];
		var btn = null;
		for (var i = 0; i < selectors.length; i++) {
			btn = document.querySelector(selectors[i]);
			if (btn) break;
		}
		if (!btn) {
			var els = document.querySelectorAll('span, button, a, div');
			for (var el of els) {
				if (el.textContent && el.textContent.indexOf('立即投稿') !== -1 && el.offsetParent !== null) {
					btn = el;
					break;
				}
			}
		}
		if (!btn) return JSON.stringify({status: 'NOT_FOUND'});
		btn.scrollIntoView({block: 'center'});
		var rect = btn.getBoundingClientRect();
		// 检查按钮是否禁用
		var disabled = btn.disabled || btn.classList.contains('disabled') || btn.getAttribute('disabled') !== null;
		// 检查按钮颜色（灰色=禁用）
		var style = window.getComputedStyle(btn);
		var isGray = style.color.indexOf('169') !== -1 || style.color.indexOf('153') !== -1 || style.opacity < 1;
		return JSON.stringify({
			status: 'FOUND',
			tag: btn.tagName,
			className: btn.className || '',
			text: btn.textContent.trim().substring(0, 30),
			x: rect.x + rect.width / 2,
			y: rect.y + rect.height / 2,
			width: rect.width,
			height: rect.height,
			disabled: disabled,
			isGray: isGray,
			color: style.color,
			opacity: parseFloat(style.opacity)
		});
	}`)
	if err != nil {
		return fmt.Errorf("定位投稿按钮失败: %w", err)
	}
	if infoRes == nil {
		return fmt.Errorf("投稿按钮无响应")
	}
	infoVal := infoRes.Value.Str()
	fmt.Printf("[BILI] 投稿按钮信息: %s\n", infoVal)

	if strings.Contains(infoVal, "NOT_FOUND") {
		return fmt.Errorf("查找投稿按钮失败")
	}

	// 解析按钮信息
	var btnInfo struct {
		Status   string  `json:"status"`
		Tag      string  `json:"tag"`
		ClassName string `json:"className"`
		Text     string  `json:"text"`
		X        float64 `json:"x"`
		Y        float64 `json:"y"`
		Width    float64 `json:"width"`
		Height   float64 `json:"height"`
		Disabled bool    `json:"disabled"`
		IsGray   bool    `json:"isGray"`
		Color    string  `json:"color"`
		Opacity  float64 `json:"opacity"`
	}
	if jsonErr := json.Unmarshal([]byte(infoVal), &btnInfo); jsonErr != nil || btnInfo.Status != "FOUND" {
		return fmt.Errorf("解析投稿按钮信息失败: %v", jsonErr)
	}

	if btnInfo.Disabled {
		return fmt.Errorf("投稿按钮已禁用，表单可能有未填项")
	}
	fmt.Printf("[BILI] 投稿按钮状态: disabled=%v, color=%s, opacity=%.2f\n", btnInfo.Disabled, btnInfo.Color, btnInfo.Opacity)

	// 用 rod 原生 Mouse.Click() — 通过 CDP Input.dispatchMouseEvent 模拟真实鼠标点击
	fmt.Println("[BILI] 使用 rod 原生 Mouse.Click 点击投稿按钮")
	mouse := u.page.Mouse
	_ = mouse.MoveTo(proto.Point{X: btnInfo.X, Y: btnInfo.Y})
	time.Sleep(200 * time.Millisecond)
	_ = mouse.Click(proto.InputMouseButtonLeft, 1)
	fmt.Println("[BILI] rod Mouse.Click 已执行")

	// 等待确认弹窗出现
	time.Sleep(3 * time.Second)
	u.takeScreenshot("after_submit")

	// 检查并处理确认弹窗（B站投稿有二次确认）
	u.handleConfirmDialog()

	// 再等一会看是否跳转
	time.Sleep(5 * time.Second)
	u.takeScreenshot("after_confirm")

	// 检查页面是否跳转到稿件管理页
	urlRes, _ := u.page.Timeout(5 * time.Second).Eval(`() => window.location.href`)
	if urlRes != nil {
		url := urlRes.Value.Str()
		fmt.Printf("[BILI] 提交后页面URL: %s\n", url)
		if strings.Contains(url, "/video/manage") || strings.Contains(url, "/platform/edit") {
			fmt.Println("[BILI] ✅ 已跳转到稿件管理页，投稿成功")
			return nil
		}
	}

	// 检查是否有表单验证错误
	errRes, _ := u.page.Timeout(5 * time.Second).Eval(`() => {
		var toasts = document.querySelectorAll('.bcc-toast, [class*="toast-tip"], [class*="error-tip"], [class*="error-msg"]');
		var msgs = [];
		toasts.forEach(function(el) {
			var t = el.textContent.trim();
			if (t && t.length > 2 && t.length < 100) {
				if (!/^\d+\+?$/.test(t) && t.indexOf('更新推送') === -1 && t.indexOf('不生成') === -1) {
					msgs.push(t);
				}
			}
		});
		return msgs.length > 0 ? msgs.join(' | ') : 'NO_ERRORS';
	}`)
	if errRes != nil {
		checkVal := errRes.Value.Str()
		if checkVal != "NO_ERRORS" {
			fmt.Printf("[BILI] 投稿后提示: %s\n", checkVal)
		} else {
			fmt.Println("[BILI] 投稿后无错误提示")
		}
	}
	return nil
}

// handleConfirmDialog 检测并处理B站投稿确认弹窗，用 rod 原生 Mouse.Click 点击确认按钮
func (u *BilibiliUploader) handleConfirmDialog() {
	// 查找确认弹窗中的确认按钮
	dialogRes, err := u.page.Timeout(10 * time.Second).Eval(`() => {
		// 查找所有可见的弹窗
		var dialogs = document.querySelectorAll('.bcc-dialog, [class*="dialog-body"], [class*="modal-body"]');
		var dialog = null;
		for (var d of dialogs) {
			if (d.offsetParent !== null) { dialog = d; break; }
		}
		if (!dialog) {
			// 也检查全屏遮罩下的弹窗
			var wraps = document.querySelectorAll('.bcc-dialog__wrap, [class*="dialog-wrap"]');
			for (var w of wraps) {
				if (w.offsetParent !== null || getComputedStyle(w).display !== 'none') { dialog = w; break; }
			}
		}
		if (!dialog) return JSON.stringify({status: 'NO_DIALOG'});

		// 获取弹窗文本内容用于日志
		var dialogText = dialog.textContent.trim().substring(0, 200);

		// 在弹窗内查找按钮（B站弹窗通常有两个按钮：主按钮+次按钮）
		var btns = dialog.querySelectorAll('button, .bcc-button, [class*="btn"], span[class*="submit"], a');
		var visibleBtns = [];
		for (var b of btns) {
			if (b.offsetParent !== null && b.offsetWidth > 0 && b.offsetHeight > 0) {
				visibleBtns.push(b);
			}
		}

		// 第1优先级：关闭类按钮（灰色次按钮）—— 用于关闭提示类弹窗，不影响投稿流程
		var closeKeywords = ['暂不设置', '稍后再说', '以后再说', '我知道了', '知道了', '关闭', '取消', '跳过', '暂不', '不用了'];
		var targetBtn = null;
		for (var b of visibleBtns) {
			var t = (b.textContent || '').trim();
			for (var kw of closeKeywords) {
				if (t.indexOf(kw) !== -1) { targetBtn = b; break; }
			}
			if (targetBtn) break;
		}

		// 第2优先级：确认类按钮（蓝色主按钮）—— 用于投稿确认等操作弹窗
		if (!targetBtn) {
			var confirmKeywords = ['确认', '确定', '是', '投稿', '同意', '继续', '好的', '完成', '去试试', '立即体验'];
			for (var b of visibleBtns) {
				var t = (b.textContent || '').trim();
				for (var kw of confirmKeywords) {
					if (t.indexOf(kw) !== -1) { targetBtn = b; break; }
				}
				if (targetBtn) break;
			}
		}

		// 第3优先级：如果弹窗只有一个可见按钮，直接用它
		if (!targetBtn && visibleBtns.length === 1) {
			targetBtn = visibleBtns[0];
		}

		// 第4优先级：弹窗有多个按钮但都没匹配到，取最后一个（通常是关闭/取消类）
		if (!targetBtn && visibleBtns.length > 0) {
			targetBtn = visibleBtns[visibleBtns.length - 1];
		}

		// 如果没有可见按钮，说明不是真正弹出的弹窗（可能是页面DOM中的隐藏容器）
		if (!targetBtn) return JSON.stringify({status: 'NO_DIALOG', reason: 'no_visible_btns', visibleBtnCount: visibleBtns.length});

		targetBtn.scrollIntoView({block: 'center'});
		var rect = targetBtn.getBoundingClientRect();
		return JSON.stringify({
			status: 'FOUND',
			text: targetBtn.textContent.trim().substring(0, 30),
			className: targetBtn.className || '',
			x: rect.x + rect.width / 2,
			y: rect.y + rect.height / 2,
			width: rect.width,
			height: rect.height,
			dialogText: dialogText
		});
	}`)
	if err != nil || dialogRes == nil {
		fmt.Printf("[BILI] 确认弹窗检测失败: %v\n", err)
		return
	}

	dialogVal := dialogRes.Value.Str()
	fmt.Printf("[BILI] 确认弹窗检测: %s\n", dialogVal)

	if strings.Contains(dialogVal, "NO_DIALOG") {
		fmt.Println("[BILI] 无确认弹窗")
		return
	}

	if strings.Contains(dialogVal, "NO_CONFIRM_BTN") {
		fmt.Println("[BILI] 弹窗存在但未找到确认按钮")
		return
	}

	// 解析确认按钮坐标，用 rod 原生 Mouse.Click 点击
	var confirmInfo struct {
		Status     string  `json:"status"`
		Text       string  `json:"text"`
		ClassName  string  `json:"className"`
		X          float64 `json:"x"`
		Y          float64 `json:"y"`
		Width      float64 `json:"width"`
		Height     float64 `json:"height"`
		DialogText string  `json:"dialogText"`
	}
	if jsonErr := json.Unmarshal([]byte(dialogVal), &confirmInfo); jsonErr != nil || confirmInfo.Status != "FOUND" {
		fmt.Printf("[BILI] 解析确认按钮信息失败: %v\n", jsonErr)
		return
	}

	fmt.Printf("[BILI] 确认按钮: text=%s, className=%s, x=%.0f, y=%.0f\n", confirmInfo.Text, confirmInfo.ClassName, confirmInfo.X, confirmInfo.Y)
	fmt.Printf("[BILI] 弹窗内容: %s\n", confirmInfo.DialogText)

	// 用 rod 原生 Mouse.Click 点击确认按钮
	mouse := u.page.Mouse
	_ = mouse.MoveTo(proto.Point{X: confirmInfo.X, Y: confirmInfo.Y})
	time.Sleep(200 * time.Millisecond)
	_ = mouse.Click(proto.InputMouseButtonLeft, 1)
	fmt.Println("[BILI] 确认按钮 Mouse.Click 已执行")
}

func (u *BilibiliUploader) takeScreenshot(name string) {
	screenDir := os.Getenv("SCREENSHOT_DIR")
	if screenDir == "" {
		screenDir = "/tmp/screenshots"
	}
	os.MkdirAll(screenDir, 0755)
	filePath := filepath.Join(screenDir, name+".png")
	img, err := u.page.Screenshot(true, nil)
	if err != nil {
		fmt.Printf("[BILI] 截图失败 %s: %v\n", name, err)
		return
	}
	if writeErr := os.WriteFile(filePath, img, 0644); writeErr != nil {
		fmt.Printf("[BILI] 保存截图失败 %s: %v\n", name, writeErr)
		return
	}
	fmt.Printf("[BILI] 截图已保存: %s (%d bytes)\n", filePath, len(img))
}

func (u *BilibiliUploader) Close() {
	if u.browser != nil {
		// 通过 CDP 正常关闭浏览器，cookies 会自动 flush 到 userDataDir
		u.browser.MustClose()
	}
	// 不再调用 launcher.Cleanup() —— 它会执行 os.RemoveAll(userDataDir)，
	// 把 bilibili_chrome_profile 整个目录连同登录态一起删除，
	// 导致每次上传后登录信息丢失、下次必须重新扫码。
}

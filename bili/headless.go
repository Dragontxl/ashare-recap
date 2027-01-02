package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/go-rod/rod"
	"github.com/go-rod/rod/lib/proto"
)

// UploadToBilibiliHeadless 无头上传：使用预置 Cookie，不再手动扫码。
// 与桌面端 UploadToBilibili 逻辑一致，但浏览器 Headless(true) 并跳过登录等待。
// 返回 B站 BV ID（投稿成功后从页面 URL 提取）。
func UploadToBilibiliHeadless(videoPath, cookiePath, coverPath, title, tags, desc, visibility string) (string, error) {
	if _, err := os.Stat(videoPath); err != nil {
		return "", fmt.Errorf("视频文件不存在: %s", videoPath)
	}
	exeDir := getExeDir()
	userDataDir := filepath.Join(exeDir, "bilibili_chrome_profile_headless")
	os.MkdirAll(userDataDir, 0755)

	uploader := &BilibiliUploader{
		userDataDir:   userDataDir,
		videoPath:     videoPath,
		coverPath:     coverPath,
		homeURL:       "https://www.bilibili.com/",
		uploadURL:     "https://member.bilibili.com/platform/upload/video/frame?page_from=creative_home_top_upload",
		logFn:         func(level, msg string) { fmt.Println("[" + level + "] " + msg) },
		Title:         title,
		Tags:          splitTags(tags),
		Description:   desc,
		Visibility:    visibility,
		AIDeclaration: true,
		District:      "资讯",
		Headless:      true,
	}

	if err := uploader.initBrowser(); err != nil {
		return "", fmt.Errorf("初始化浏览器失败: %w", err)
	}
	defer uploader.Close()

	// 注入 Cookie（跳过手动登录）；若无效则报错退出，交由网页平台刷新登录。
	if cookiePath != "" {
		if err := uploader.loadCookies(cookiePath); err != nil {
			return "", fmt.Errorf("加载Cookie失败: %w", err)
		}
	}

	uploader.page.MustNavigate(uploader.uploadURL)
	uploader.page.MustWaitLoad()
	time.Sleep(5 * time.Second)

	// 登录态检测：若 Cookie 失效，页面会被重定向到登录页，快速失败而非空等
	curURL, _ := uploader.page.Eval(`() => window.location.href`)
	if curURL != nil {
		u := curURL.Value.Str()
		if strings.Contains(u, "passport.bilibili.com/login") || strings.Contains(u, "passport.bilibili.com/sso") {
			return "", fmt.Errorf("登录态失效，页面被重定向到登录页: %s （需重新导出B站Cookie并上传R2: one_minute_recap/.bili_cookies.json）", u)
		}
	}
	// 兜底检测：页面是否有登录表单元素
	loggedIn, _ := uploader.page.Eval(`() => {
		return !document.querySelector('input[placeholder*="账号"], input[type="password"], .login-container, #login-account');
	}`)
	if loggedIn != nil && !loggedIn.Value.Bool() {
		return "", fmt.Errorf("登录态失效：上传页呈现登录表单（需重新导出B站Cookie并上传R2）")
	}
	if loggedIn != nil && loggedIn.Value.Bool() {
		fmt.Println("[BILI] 登录态 OK")
	}

	uploader.closeNotificationDialog()
	time.Sleep(2 * time.Second)

	if err := uploader.uploadVideoFile(); err != nil {
		return "", fmt.Errorf("视频上传失败: %w", err)
	}
	fmt.Println("[BILI] ✅ video 上传步骤完成")
	time.Sleep(5 * time.Second)
	uploader.takeScreenshot("01_after_video_upload")
	// 视频上传后B站可能弹出提示弹窗（如"批量上传将生成多条动态"），先关闭再继续
	uploader.handleConfirmDialog()
	uploader.takeScreenshot("01b_after_close_dialog")
	fmt.Println("[BILI] ▶ 开始上传封面...")
	uploader.uploadCover()
	fmt.Println("[BILI] ✅ 封面上传步骤完成")
	time.Sleep(2 * time.Second)
	uploader.takeScreenshot("02_after_cover")
	fmt.Println("[BILI] ▶ 开始填写标题...")
	if err := uploader.fillTitle(); err != nil {
		fmt.Println("[WARN] 填写标题失败:", err)
	} else {
		fmt.Println("[BILI] ✅ 标题填写完成")
	}
	time.Sleep(2 * time.Second)
	uploader.takeScreenshot("03_after_title")
	fmt.Println("[BILI] ▶ 开始选择创作声明...")
	uploader.handleConfirmDialog()
	uploader.selectAIDeclaration()
	fmt.Println("[BILI] ✅ 创作声明步骤完成")
	time.Sleep(2 * time.Second)
	uploader.takeScreenshot("04_after_ai_declaration")
	fmt.Println("[BILI] ▶ 开始选择分区...")
	uploader.handleConfirmDialog()
	uploader.selectDistrictNews()
	fmt.Println("[BILI] ✅ 分区选择完成")
	time.Sleep(2 * time.Second)
	uploader.takeScreenshot("05_after_district")
	fmt.Println("[BILI] ▶ 开始填写标签...")
	uploader.handleConfirmDialog()
	if err := uploader.fillTags(); err != nil {
		fmt.Println("[WARN] 填写标签失败:", err)
	} else {
		fmt.Println("[BILI] ✅ 标签填写完成")
	}
	time.Sleep(2 * time.Second)
	uploader.takeScreenshot("06_after_tags")
	fmt.Println("[BILI] ▶ 开始填写简介...")
	uploader.handleConfirmDialog()
	if err := uploader.fillDescription(); err != nil {
		fmt.Println("[WARN] 填写简介失败:", err)
	} else {
		fmt.Println("[BILI] ✅ 简介填写完成")
	}
	time.Sleep(2 * time.Second)
	uploader.takeScreenshot("07_after_description")
	fmt.Println("[BILI] ▶ 开始设置可见性...")
	uploader.handleConfirmDialog()
	uploader.setVideoVisibility()
	fmt.Println("[BILI] ✅ 可见性设置完成")
	time.Sleep(2 * time.Second)
	uploader.takeScreenshot("08_after_visibility")
	fmt.Println("[BILI] ▶ 开始提交投稿...")
	if err := uploader.submitVideo(); err != nil {
		return "", fmt.Errorf("投稿提交失败: %w", err)
	}
	fmt.Println("[BILI] 投稿成功, 等待审核后从个人空间获取播放地址...")

	// 投稿后视频需要审核，从个人空间页轮询查找
	// 注意：job 超时 30 分钟，轮询上限必须留足构建/上传余量，否则被 job 超时取消
	bvid := uploader.waitForVideoOnSpace(title, 20*time.Minute, 2*time.Minute)
	if bvid != "" {
		fmt.Printf("[BILI] 找到视频: bvid=%s\n", bvid)
	} else {
		fmt.Println("[BILI] 超时未在个人空间找到视频")
	}
	return bvid, nil
}

// loadCookies 从 JSON 文件（数组：[{name,value,domain,path,...}]）注入登录态。
func (u *BilibiliUploader) loadCookies(path string) error {
	data, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	var raw []map[string]interface{}
	if err := json.Unmarshal(data, &raw); err != nil {
		return fmt.Errorf("Cookie JSON 解析失败: %w", err)
	}
	cookies := make([]*proto.NetworkCookieParam, 0, len(raw))
	for _, m := range raw {
		name, _ := m["name"].(string)
		value, _ := m["value"].(string)
		if name == "" {
			continue
		}
		value = cleanCookieValue(value)
		if value == "" {
			continue
		}
		domain, _ := m["domain"].(string)
		if domain == "" {
			domain = ".bilibili.com"
		}
		pathC, _ := m["path"].(string)
		if pathC == "" {
			pathC = "/"
		}
		c := &proto.NetworkCookieParam{
			Name:     name,
			Value:    value,
			Domain:   domain,
			Path:     pathC,
			Secure:   true,
			HTTPOnly: false,
			SameSite: "Lax",
		}
		if exp, ok := m["expirationDate"].(float64); ok && exp > 0 {
			c.Expires = proto.TimeSinceEpoch(exp)
		}
		cookies = append(cookies, c)
	}
	if len(cookies) == 0 {
		return fmt.Errorf("Cookie 为空")
	}
	if err := u.page.SetCookies(cookies); err != nil {
		return fmt.Errorf("SetCookies 失败: %w", err)
	}
	fmt.Printf("[BILI] 已注入 %d 个 Cookie\n", len(cookies))
	fmt.Printf("[BILI] 已注入 %d 个 Cookie\n", len(cookies))
	return nil
}

// cleanCookieValue 清洗 cookie 值：浏览器扩展导出时可能在值前附加二进制加密前缀，
// 提取最后一个连续可打印 ASCII 子串作为实际 cookie 值（值总是在末尾）。
func cleanCookieValue(raw string) string {
	best := ""
	cur := strings.Builder{}
	for _, b := range []byte(raw) {
		if b >= 0x20 && b < 0x7f {
			cur.WriteByte(b)
		} else {
			if cur.Len() > 0 {
				best = cur.String()
			}
			cur.Reset()
		}
	}
	if cur.Len() > 0 {
		best = cur.String()
	}
	return best
}


// waitForVideoOnSpace 轮询 B站 个人空间页，查找包含指定标题的视频链接。
// 每隔 retryInterval 检查一次，最长等待 maxWait。
const spaceURL = "https://space.bilibili.com/1912112607"

func (u *BilibiliUploader) waitForVideoOnSpace(title string, maxWait, retryInterval time.Duration) string {
	// 用新 tab 查询，避免污染上传页面状态
	page, err := u.browser.Page(proto.TargetCreateTarget{})
	if err != nil {
		fmt.Printf("[BILI] 创建查询 tab 失败: %v\n", err)
		return ""
	}
	defer page.Close()

	deadline := time.Now().Add(maxWait)
	attempt := 0
	for time.Now().Before(deadline) {
		attempt++
		fmt.Printf("[BILI] 第 %d 次查询个人空间...\n", attempt)

		pg := page.Timeout(30 * time.Second)
		if err := pg.Navigate(spaceURL); err != nil {
			fmt.Printf("[BILI] 导航个人空间失败: %v\n", err)
		}
		time.Sleep(5 * time.Second)

		elements, err := page.Elements("a")
		if err != nil {
			fmt.Printf("[BILI] 查询元素失败: %v\n", err)
		} else {
			for _, el := range elements {
				text, _ := el.Text()
				if strings.Contains(text, title) {
					href, _ := el.Attribute("href")
					if href != nil && *href != "" {
						bvid := extractBVID(*href)
						if bvid != "" {
							return bvid
						}
					}
				}
			}
		}

		if time.Now().Add(retryInterval).Before(deadline) {
			fmt.Printf("[BILI] 未找到, %d 分钟后重试...\n", int(retryInterval.Minutes()))
			time.Sleep(retryInterval)
		} else {
			break
		}
	}
	return ""
}

// extractBVID 从 B站 URL 中提取 BV ID（如 BV1xxxxxx）。
func extractBVID(href string) string {
	// 处理 //www.bilibili.com/video/BVxxxxxx 格式
	idx := strings.Index(href, "/BV")
	if idx == -1 {
		return ""
	}
	rest := href[idx+1:] // BVxxxxxx...
	end := strings.IndexAny(rest, "/? ")
	if end == -1 {
		return rest
	}
	return rest[:end]
}

func splitTags(tags string) []string {
	if tags == "" {
		return []string{"股市", "A股", "复盘"}
	}
	parts := strings.Split(tags, ",")
	out := make([]string, 0, len(parts))
	for _, p := range parts {
		p = strings.TrimSpace(p)
		if p != "" {
			out = append(out, p)
		}
	}
	return out
}

// 避免未使用导入告警
var _ = rod.New

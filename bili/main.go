package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"
)

func getExeDir() string {
	exe, err := os.Executable()
	if err != nil {
		return "."
	}
	return filepath.Dir(exe)
}

func main() {
	video := flag.String("video", "", "本地视频路径")
	cookies := flag.String("cookies", ".bili_cookies.json", "B站登录 Cookie JSON 路径")
	cover := flag.String("cover", "", "封面图片路径（视频首帧）")
	title := flag.String("title", "", "视频标题")
	tags := flag.String("tags", "股市,A股,复盘", "标签逗号分隔")
	desc := flag.String("desc", "", "简介")
	descFile := flag.String("desc-file", "", "简介文本文件（优先于 --desc）")
	visibility := flag.String("visibility", "public", "public/private")
	resultPath := flag.String("result", "bili_result.json", "结果 JSON 输出路径")
	flag.Parse()

	if *video == "" {
		fmt.Println("必须指定 --video")
		os.Exit(2)
	}
	text := *desc
	if *descFile != "" {
		if b, err := os.ReadFile(*descFile); err == nil {
			text = strings.TrimSpace(string(b))
		}
	}
	vt := strings.TrimSpace(*title)
	if vt == "" {
		vt = strings.TrimSuffix(filepath.Base(*video), filepath.Ext(*video))
	}

	bvid, err := UploadToBilibiliHeadless(*video, *cookies, *cover, vt, *tags, text, *visibility)
	result := map[string]any{
		"ok":         err == nil,
		"bvid":       bvid,
		"url":        "",
		"title":      vt,
		"tags":       *tags,
		"desc":       text,
		"visibility": *visibility,
		"uploadedAt": time.Now().UTC().Format(time.RFC3339),
		"error":      "",
	}
	if err != nil {
		result["error"] = err.Error()
		fmt.Println("[BILI] 上传失败:", err)
	} else {
		if bvid != "" {
			result["url"] = "https://www.bilibili.com/video/" + bvid
		}
		fmt.Println("[BILI] 上传成功:", vt, bvid)
	}
	if b, e := json.MarshalIndent(result, "", "  "); e == nil {
		_ = os.WriteFile(*resultPath, b, 0644)
	}
	if err != nil {
		os.Exit(1)
	}
}

#!/usr/bin/env bash
# Review current CLI help first: sau x --help && sau x upload-article --help
set -euo pipefail

account="account_a"

# 1) Login (visible Chrome; the user completes login / 2FA manually)
sau x login --account "$account" --expected-name "@your_handle"
sau x check --account "$account"

# 2) X Article long-form post (requires X Articles / Premium+ access)
#    --prepare-only fills the editor/draft without publishing; confirm before removing it.
sau x upload-article \
  --account "$account" \
  --title "同一角色、同一提示词：3 个本地出图模型实测" \
  --content-file "articles/demo.md" \
  --cover "articles/images/01-cover.jpg" \
  --prepare-only

# 3) Single image + text post (<= 280 weighted chars, <= 4 images)
sau x upload-post \
  --account "$account" \
  --text "同一角色、同一提示词，3 个本地出图模型实测。" \
  --image "articles/images/04-compare-case01.jpg" \
  --alt "三模型并排对比" \
  --prepare-only

# 4) Thread (posts separated by a line with ---)
sau x upload-thread \
  --account "$account" \
  --content-file "articles/thread.md" \
  --prepare-only

# 5) Video post (MP4/MOV H.264/AAC, <= 512 MB)
sau x upload-video \
  --account "$account" \
  --file "videos/demo.mp4" \
  --text "本地 3D 卡通短片测试片段。" \
  --prepare-only

# 6) Verify a published result read-only (never re-post on timeout / submission_unknown)
sau x verify --account "$account" --result "cookies/x_results/demo-result.json"

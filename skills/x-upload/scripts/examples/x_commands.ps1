# Review current CLI help before running: sau x --help; sau x upload-article --help
# --prepare-only fills the editor/draft without publishing.

$account = "account_a"

sau x login --account $account --expected-name "@your_handle"
sau x check --account $account

sau x upload-article `
  --account $account `
  --title "同一角色、同一提示词：3 个本地出图模型实测" `
  --content-file "articles/demo.md" `
  --cover "articles/images/01-cover.jpg" `
  --prepare-only

sau x upload-post `
  --account $account `
  --text "同一角色、同一提示词，3 个本地出图模型实测。" `
  --image "articles/images/04-compare-case01.jpg" `
  --alt "三模型并排对比" `
  --prepare-only

sau x upload-thread --account $account --content-file "articles/thread.md" --prepare-only

sau x upload-video `
  --account $account `
  --file "videos/demo.mp4" `
  --text "本地 3D 卡通短片测试片段。" `
  --prepare-only

sau x verify --account $account --result "cookies/x_results/demo-result.json"

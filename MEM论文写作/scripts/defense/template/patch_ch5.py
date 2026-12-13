from pathlib import Path

p = Path('scripts/defense/template/chapter_defense.ps1')
s = p.read_text(encoding='utf-8')

# The base generator already renders each siting page; Chapter 5 stays multi-page.
# 1) Keep the base '需求转换' page but relabel it as step 6 with more time.
s = s.replace("Page '三月选址 · 需求转换' '同一张预测矩阵，有两种加总方向' 42",
              "Page '第 6 步 · 周需求' '同一张预测矩阵，有两种加总方向' 30")
# 2) Update the trimmed 配桩 rule: step 7 with a bit more time.
s = s.replace("Page '第 7 步 · 配桩' '分区周需求怎样变成每站桩数' 22",
              "Page '第 7 步 · 配桩' '分区周需求怎样变成每站桩数' 26")
# 3) Restore the constraint-check page as its own step 9 (it was deleted).
s = s.replace('$generator=[regex]::Replace($generator,"(?s)Page \'三月选址 · 约束检查\'.*?(?=Page \'三月选址 · 搜索\')","")',
              '$generator=[regex]::Replace($generator,"(?s)Page \'三月选址 · 约束检查\'.*?(?=Page \'三月选址 · 搜索\')","Page \'第 9 步 · 约束检查\' \'先核对预算、间距、接入和点位资格\' 25 \'第九步核验可行性。总成本不超过八千五百万元，入选站间距至少零点八公里。各区入选桩数乘六十千瓦，与归档的分区接入上限比较。还检查点位用地、规划标记和桩数限制。C000 的八十桩，在接入校核里贡献四千八百千瓦。\' {\n'
              '    Grid 52 148 @(196,370,290) 51 @(\'约束|计算或读取|通过条件\',\'总预算|累加选中站点模型成本|≤ 8,500 万元\',\'最小间距|检查所有入选点对的距离|≥ 0.8 km\',\'分区接入|同区入选桩数之和 × 60 kW|≤ 归档分区接入上限\',\'候选点资格|读取用地、规划标记与桩数限制|标记有效且在桩数上下限内\')\n'
              '    Caption \'示例：C000 配 80 桩，贡献 80 × 60 = 4,800 kW，再按所属区累计。\'\n'
              '}\n'
              '")')
# 4) Search page: relabel step 10 with more time and a non-dominated explanation.
s = s.replace("Page '第 9–10 步 · 约束与搜索' '先筛可行，再保留非支配方案' 24",
              "Page '第 10 步 · 搜索' '反复评估站点组合，保留可行的折中方案' 28")
s = s.replace("Caption '预算 8,500 万、站距 ≥ 0.8 km、分区接入 ≤ 归档上限、点位资格有效。'",
              "Caption '非支配：可行集中找不到三项均不差且至少一项更好的已搜到方案。'")
# 5) TOPSIS page: step 11 with more time.
s = s.replace("Page '第 11 步 · 排序' '三列指标归一化加权，贴近度选首选' 22",
              "Page '第 11 步 · 排序' '三列指标归一化加权，贴近度选首选' 26")
# 6) Point-result page: step 12 with more time.
s = s.replace("Page '三月选址 · 点位结果' '把平衡方案落到地图上的 12 个点' 31",
              "Page '第 12 步 · 点位结果' '把平衡方案落到地图上的 12 个点' 34")
# 7) Fair-comparison page keeps step 12 label.
s = s.replace("Page '三月选址 · 公平比较' '两套布局冻结后，放到同一份需求下打分' 40",
              "Page '第 12 步 · 公平比较' '两套布局冻结后，放到同一份需求下打分' 42")
# 8) Trim chapter 4 prediction pages (steps 1-5).
for old, new in [
    ("Page '第 1 步 · 四路输入' '每个分区每小时，读出四个数' 26", "Page '第 1 步 · 四路输入' '每个分区每小时，读出四个数' 22"),
    ("Page '第 2 步 · 图-GRU' '24 步历史编码，一次输出 168 步' 26", "Page '第 2 步 · 图-GRU' '24 步历史编码，一次输出 168 步' 22"),
    ("Page '第 3 步 · 同小时 WMA' '每个目标钟点，加权最近 14 个同钟点' 25", "Page '第 3 步 · 同小时 WMA' '每个目标钟点，加权最近 14 个同钟点' 20"),
    ("Page '第 4 步 · 融合' '权重 0.60 在验证期选出，发布时先集成' 26", "Page '第 4 步 · 融合' '权重 0.60 在验证期选出，发布时先集成' 22"),
    ("Page '第 5 步 · 回测' '六周滚动预测，用实测逐格评分' 30", "Page '第 5 步 · 回测' '六周滚动预测，用实测逐格评分' 26"),
    ("Page '第 5 步 · 尺度结论' '小时误差与周需求误差要分开看' 32", "Page '第 5 步 · 尺度结论' '小时误差与周需求误差要分开看' 28"),
]:
    assert old in s, old[:40]
    s = s.replace(old, new)
# 9) Update the intro copy about the structure.
s = s.replace('主讲从研究背景、文献依据和深圳案例切入，按 12 步概括每步的计算思路，再讲工程落地和研究边界。',
              '主讲从研究背景、文献依据和深圳案例切入，第四章概括预测怎么算，第五章逐页展开选址计算，最后讲工程落地和研究边界。')
assert '第 9 步 · 约束检查' in s
p.write_text(s, encoding='utf-8')
print('patched ok')

使用之前域内存
Domain-EMA 检索命中 7 条相关记忆（domain=its， task_type=predict）：

方向性结论（positive）：图时空模型在 METR-LA 上表现强劲;自适应图学习优于静态邻接矩阵
方向性结论（负面）：纯 LSTM/GRU 无图结构在 METR-LA 上表现较差;随机划分导致数据泄露
策略记忆：GAT+GRU 存在 GPU OOM 风险需控制 batch size;必须使用 80/10/10 时序划分;需 3-5 个种子取平均以保证可复现性
排序假设
1. GAT+GRU 在短中期 horizon 上优于 DCRNN，但长 horizon 优势衰减
主张：GAT+GRU 在 15min/30minute horizon 上 MAE 显著低于 DCRNN（≥2% 改进），但在 60min horizon 上差距缩小至 <1% 或无统计显著性
可证伪：若 15min/30min/60min 三个 horizon 上 GAT+GRU 的 MAE 均不低于 DCRNN（差异 <0.5% 或反向），则假设被否定。最小实验：固定数据集、模型架构、训练配置，3 个种子跑完三个 horizon 对比
期望效应：15min MAE 改进 2-4%（绝对值 ~0.3-0.5），30min 改进 1.5-3%，60min 改进 0.5-1.5%。效应量随 horizon 延长单调递减
风险：
GAT 的注意力机制可能在长 horizon 上过度关注局部邻居，丢失全局传播信息
DCRNN 的扩散卷积本身建模了多步传播，长 horizon 上可能更稳健
若 60min 上两者均接近性能天花板（MAE 差异 < 测量噪声），则无法验证衰减效应
2. GAT+GRU 的优势来源于自适应图学习而非注意力机制本身
主张：GAT+GRU 使用自适应图学习时优于 DCRNN，但使用静态邻接矩阵时性能持平或劣于 DCRNN
可证伪：若 GAT+GRU（静态邻接）的 MAE 与 DCRNN 无显著差异（<0.5%），或与自适应版本差异 <1%，则假设被否定。最小实验：2×2 消融（GAT+GRU vs DCRNN × 静态图 vs 自适应图），固定其他超参
期望效应：自适应图版本 MAE 改进 2-4%（vs DCRNN），静态图版本 MAE 改进 <1% 或反向。自适应 vs 静态的差异在 GAT+GRU 上应 ≥1.5%
风险：
GAT 的注意力权重本身可能捕捉动态关系，即使静态图也可能有微弱优势
DCRNN 的扩散卷积隐式学习图结构，与显式自适应图学习的差异可能不显著
若静态图版本也优于 DCRNN，则优势来源归因失败
3. GAT+GRU 的跨种子稳定性劣于 DCRNN
主张：GAT+GRU 在 5 个随机种子上的 MAE 标准差显著高于 DCRNN（≥10% 相对差异），表明其训练过程对初始化更敏感
可证伪：若 GAT+GRU 的 MAE 标准差 ≤ DCRNN 的标准差，或相对差异 <5% 则假设被否定。最小实验：5 个种子（固定数据划分、超参），计算每个 horizon 上两模型的标准差和变异系数
期望效应：GAT+GRU 的 MAE std 比 DCRNN 高 10-20%（相对值）。15min horizon 上 GAT+GRU std ~0.15-0.20，DCRNN std ~0.12-0.16
风险：
若两者 std 均很小（<0.05），则差异无实际意义
GAT 的注意力机制可能引入训练不稳定性（梯度方差大），但也可能通过自适应权重补偿初始化差异
若 GAT+GRU 均值更优但方差更大，则“稳定超越”的主张需要重新定义
4. GAT+GRU 的改进幅度小于已有自适应图基线（如 AGCRN）
主张：GAT+GRU 在 METR-LA 上的 MAE 改进幅度（vs DCRNN）小于 AGCRN 等已有自适应图模型的改进幅度，表明其并非当前最优方案
可证伪：若 GAT+GRU 的 MAE ≤ AGCRN 的 MAE（差异 <0.5%），则假设被否定。最小实验：在相同配置下对比 GAT+GRU、AGCRN、DCRNN 三个模型
期望效应：GAT+GRU MAE 介于 DCRNN 和 AGCRN 之间。vs DCRNN 改进 2-3%，但 vs AGCRN 劣 1-2%。AGCRN 的改进幅度应 ≥ GAT+GRU 的 1.3 倍
风险：
AGCRN 的实现细节（如节点嵌入维度、训练策略）可能影响公平对比
若 GAT+GRU 与 AGCRN 性能持平，则无法判断相对优劣
该假设验证后仅说明“非最优”，不否定 GAT+GRU 的有效性
5. GAT+GRU 在计算效率上劣于 DCRNN（训练时间/显存）
主张：GAT+GRU 的单 epoch 训练时间比 DCRNN 长 ≥30%，且峰值显存高 ≥20%，限制其在大规模路网上的可扩展性
可证伪：若 GAT+GRU 的训练时间 ≤ DCRNN 的 1.2 倍，或显存 ≤ 1.1 倍，则假设被否定。最小实验：固定 batch size、序列长度，测量 10 个 epoch 的平均时间和峰值显存
期望效应：GAT+GRU 训练时间比 DCRNN 长 30-50%（注意力计算开销），显存高 20-35%（存储注意力矩阵）。但推理时间差异 <15%
风险：
若 batch size 受 OOM 限制而减小，则实际训练时间差异可能更大
计算效率差异可能通过并行优化（如稀疏注意力）缩小
该假设验证后仅说明效率代价，不影响预测性能主张


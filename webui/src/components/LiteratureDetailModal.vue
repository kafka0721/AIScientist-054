<template>
  <div v-if="literatureId" class="modal-backdrop" @click.self="$emit('close')">
    <div class="modal-box" :style="{ maxWidth: showPdfPreview ? '1080px' : '820px', transition: 'max-width 0.2s ease' }">
      <div class="modal-head">
        <span>原文溯源详情 · 文献 #{{ literatureId }}</span>
        <button class="btn btn-sm" @click="$emit('close')">关闭</button>
      </div>
      <div class="modal-body" v-if="detail">
        <div v-if="highlightQuote" class="alert alert-success">
          <strong>当前溯源定位（P.{{ highlightPage || 1 }}）：</strong>{{ highlightQuote }}
        </div>
        <h2 style="margin: 0; font-size: 18px; line-height: 1.4">{{ detail.title }}</h2>
        <div class="tag-list">
          <span class="badge badge-blue">{{ detail.year }}</span>
          <span v-if="detail.venue" class="badge">{{ detail.venue }}</span>
          <span v-if="detail.doi" class="badge badge-violet">DOI: {{ detail.doi }}</span>
          <span class="badge badge-green">流程: {{ detail.workflow_status }}</span>
          <span class="badge" :class="detail.index_status === 'indexed' ? 'badge-green' : 'badge-amber'">
            索引: {{ detail.index_status }}
          </span>
        </div>

        <div class="meta-grid">
          <div><span class="field-label">作者</span>{{ detail.authors.map((a: any) => a.name).join('、') || '未登记' }}</div>
          <div><span class="field-label">主题（正式）</span>{{ detail.topics.map((t: any) => t.name).join('、') || '待标引' }}</div>
          <div><span class="field-label">核心方法（正式）</span>{{ detail.methods.join('、') || '暂无' }}</div>
          <div><span class="field-label">评测数据集（正式）</span>{{ detail.datasets.join('、') || '暂无' }}</div>
        </div>

        <div v-if="detail.pending_tags" class="alert alert-warn">
          <strong>存在待文献管理员审核的标签修改申请（申请人：{{ detail.pending_tags.submitted_by_name }}，批准前原正式标签保持不变）：</strong>
          <div style="margin-top: 4px; font-size: 12.5px">
            申请主题：{{ (detail.pending_tags.topic_names || []).join('、') || '沿用原主题' }} ｜
            申请方法：{{ (detail.pending_tags.methods || []).join('、') || '无' }} ｜
            申请数据集：{{ (detail.pending_tags.datasets || []).join('、') || '无' }}
          </div>
          <div v-if="detail.pending_tags.comment" style="margin-top: 4px; font-size: 12px">
            申请理由：{{ detail.pending_tags.comment }}
          </div>
        </div>

        <div>
          <span class="field-label">摘要</span>
          <div class="text-box">{{ detail.abstract || '暂无摘要' }}</div>
        </div>

        <!-- 可折叠的原版 PDF 在线阅读器（替代杂乱原始文本提取，支持页码锚点直达） -->
        <div v-if="detail.pdf_path" class="pdf-panel">
          <div class="pdf-panel-head">
            <div class="pdf-panel-info">
              <strong style="font-size: 13.5px">原版 PDF 原文预览</strong>
              <span class="badge badge-blue">共 {{ detail.page_count || '?' }} 页</span>
              <span v-if="highlightPage && highlightPage > 1" class="badge badge-green">
                自动定位至第 {{ highlightPage }} 页
              </span>
            </div>
            <div class="toolbar" style="gap: 6px">
              <button
                class="btn btn-sm"
                :class="showPdfPreview ? '' : 'btn-primary'"
                :disabled="pdfLoading"
                @click="togglePdfPreview"
              >
                {{ pdfLoading ? '加载 PDF 中...' : showPdfPreview ? '收起原版 PDF 预览' : '展开原版 PDF 预览' }}
              </button>
              <button class="btn btn-sm" :disabled="pdfLoading" @click="openPdfInNewTab">新标签页阅读</button>
              <button class="btn btn-sm" :disabled="pdfLoading" @click="downloadPdfFile">下载 PDF</button>
            </div>
          </div>

          <div v-if="pdfError" class="alert alert-error" style="margin-top: 10px">{{ pdfError }}</div>

          <div v-if="showPdfPreview && pdfViewerSrc" class="pdf-frame-wrap">
            <iframe
              :src="pdfViewerSrc"
              class="pdf-frame"
              :title="`原版 PDF 预览 - ${detail.title}`"
            />
          </div>
        </div>

        <div class="grid-2">
          <div>
            <span class="field-label">引用了谁（出边 {{ detail.citations_out.length }}）</span>
            <div v-for="c in detail.citations_out" :key="c.id" class="cite-item">
              <div><strong>→ #{{ c.target_id }} {{ c.target_title }}</strong> <span class="badge">{{ c.relation_type }} · P.{{ c.page_number }}</span></div>
              <div class="cite-quote">{{ c.context_snippet }}</div>
            </div>
            <div v-if="!detail.citations_out.length" class="muted">暂无出边引文</div>
          </div>
          <div>
            <span class="field-label">被谁引用（入边 {{ detail.citations_in.length }}）</span>
            <div v-for="c in detail.citations_in" :key="c.id" class="cite-item">
              <div><strong>← #{{ c.source_id }} {{ c.source_title }}</strong> <span class="badge">{{ c.relation_type }} · P.{{ c.page_number }}</span></div>
              <div class="cite-quote">{{ c.context_snippet }}</div>
            </div>
            <div v-if="!detail.citations_in.length" class="muted">暂无入边引文</div>
          </div>
        </div>

        <div v-if="detail.transitions?.length">
          <span class="field-label">状态流转与审批记录（操作人 · 时间 · 意见）</span>
          <div v-for="tr in detail.transitions" :key="tr.id" class="tr-row">
            <span class="badge badge-blue">{{ tr.action }}</span>
            <span>{{ tr.from_status || '初始' }} → {{ tr.to_status }}</span>
            <span>操作人：{{ tr.operator_name }}</span>
            <span class="badge">{{ (tr.created_at || '').slice(0, 19).replace('T', ' ') }}</span>
            <span class="muted">意见：{{ tr.comment || '无' }}</span>
          </div>
        </div>
      </div>
      <div class="modal-body" v-else-if="loadError">
        <div class="alert alert-error">{{ loadError }}</div>
      </div>
      <div class="modal-body" v-else>正在加载原文与引证信息...</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { api, extractError } from '@/api/client'

const props = defineProps<{
  literatureId: number | null
  highlightPage?: number
  highlightQuote?: string
}>()

defineEmits<{ (e: 'close'): void }>()

const detail = ref<any>(null)
const loadError = ref('')
const showPdfPreview = ref(false)
const pdfLoading = ref(false)
const pdfError = ref('')
const pdfBlobUrl = ref('')

const pdfViewerSrc = computed(() => {
  if (!pdfBlobUrl.value) return ''
  const page = props.highlightPage && props.highlightPage > 0 ? props.highlightPage : 1
  return `${pdfBlobUrl.value}#page=${page}`
})

function cleanupBlob() {
  if (pdfBlobUrl.value) {
    URL.revokeObjectURL(pdfBlobUrl.value)
    pdfBlobUrl.value = ''
  }
}

async function ensurePdfBlobUrl(): Promise<string> {
  if (pdfBlobUrl.value) return pdfBlobUrl.value
  if (!detail.value?.id) throw new Error('文献尚未加载完成')
  pdfLoading.value = true
  pdfError.value = ''
  try {
    const resp = await api.get(`/literatures/${detail.value.id}/attachment`, {
      responseType: 'blob',
    })
    const blob = new Blob([resp.data], { type: 'application/pdf' })
    pdfBlobUrl.value = URL.createObjectURL(blob)
    return pdfBlobUrl.value
  } catch (err) {
    pdfError.value = `原版 PDF 加载失败：${extractError(err)}`
    throw err
  } finally {
    pdfLoading.value = false
  }
}

async function togglePdfPreview() {
  if (showPdfPreview.value) {
    showPdfPreview.value = false
    return
  }
  try {
    await ensurePdfBlobUrl()
    showPdfPreview.value = true
  } catch {
    // 错误已展示在 pdfError
  }
}

async function openPdfInNewTab() {
  try {
    const url = await ensurePdfBlobUrl()
    const page = props.highlightPage && props.highlightPage > 0 ? props.highlightPage : 1
    window.open(`${url}#page=${page}`, '_blank', 'noopener')
  } catch {
    // 错误已展示在 pdfError
  }
}

async function downloadPdfFile() {
  try {
    const url = await ensurePdfBlobUrl()
    const safeTitle = String(detail.value?.title || `literature_${detail.value?.id}`)
      .replace(/[\\/:*?"<>|]/g, '_')
      .slice(0, 80)
    const a = document.createElement('a')
    a.href = url
    a.download = `${safeTitle}.pdf`
    document.body.appendChild(a)
    a.click()
    a.remove()
  } catch {
    // 错误已展示在 pdfError
  }
}

watch(
  () => props.literatureId,
  async (id) => {
    cleanupBlob()
    showPdfPreview.value = false
    pdfError.value = ''
    loadError.value = ''
    detail.value = null
    if (!id) return
    try {
      const { data } = await api.get(`/literatures/${id}`)
      detail.value = data
    } catch (err) {
      detail.value = null
      loadError.value = `加载文献详情失败：${extractError(err)}`
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  cleanupBlob()
})
</script>

<style scoped>
.meta-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 10px;
  background: #f8fafc;
  padding: 12px;
  border-radius: 8px;
  font-size: 13px;
}
.text-box {
  background: #f8fafc;
  padding: 10px 12px;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.65;
}
.pdf-panel {
  border: 1px solid var(--border);
  border-radius: 10px;
  background: #f8fafc;
  padding: 12px 14px;
}
.pdf-panel-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
}
.pdf-panel-info {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.pdf-frame-wrap {
  margin-top: 12px;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid #cbd5e1;
  background: #334155;
}
.pdf-frame {
  width: 100%;
  height: 560px;
  border: none;
  display: block;
}
.cite-item {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 10px;
  margin-bottom: 8px;
  font-size: 12px;
}
.cite-quote {
  color: var(--ink-600);
  margin-top: 4px;
}
.tr-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  font-size: 12px;
  padding: 6px 0;
  border-bottom: 1px dashed var(--border);
}
.muted {
  color: var(--ink-500);
  font-size: 12px;
}
</style>

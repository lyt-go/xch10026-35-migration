<template>
  <section class="page migration-page" data-testid="migration-window">
    <header class="page-head">
      <div>
        <h2>R7 历史报告号迁移切换窗口</h2>
        <p class="page-desc">
          旧备份查询与新签审归档放在同一个切换窗口：旧客户端继续按报告号 R7 查询原档案；
          无法确证出处的同号老包留作「待核」，不默认指向当前版本；新版确认后回滚旧接口仍可核对原件。
        </p>
      </div>
      <div class="page-actions mode-actions">
        <span class="mode-badge" :class="modeClass" data-testid="interface-mode-badge">{{ modeLabel }}</span>
        <button class="btn" data-testid="refresh-window" type="button" :disabled="loading" @click="reloadAll">
          {{ loading ? '刷新中…' : '刷新窗口' }}
        </button>
        <button class="btn" data-testid="switch-cutover" type="button" @click="switchMode('cutover')">
          保持切换窗口
        </button>
        <button class="btn" data-testid="switch-new" type="button" @click="switchMode('new')">切到新接口</button>
        <button class="btn primary" data-testid="switch-legacy" type="button" @click="switchMode('legacy')">
          恢复旧接口（回滚）
        </button>
      </div>
    </header>

    <p v-if="globalError" class="error-text global-error" role="alert" data-testid="global-error">{{ globalError }}</p>

    <div class="stat-row" data-testid="migration-stats">
      <article class="stat-card">
        <span class="stat-label">同号 R7 老包</span>
        <strong class="stat-value">{{ summary.same_report_backup_total ?? 0 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待核事项</span>
        <strong class="stat-value pending">{{ summary.pending_verify ?? 0 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已确认 / 已接出</span>
        <strong class="stat-value confirmed">{{ (summary.confirmed ?? 0) + (summary.checked_out ?? 0) }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">新版归档回执</span>
        <strong class="stat-value">{{ summary.new_archives ?? 0 }}</strong>
      </article>
    </div>

    <div class="cutover-grid">
      <!-- ================= 左：旧备份查询（旧客户端接口） ================= -->
      <section class="panel" data-testid="legacy-panel">
        <h3 class="panel-title">
          ① 旧备份查询
          <code class="api-path">/api/legacy/archive</code>
        </h3>

        <form class="filter-bar legacy-query-bar" @submit.prevent="legacyQuery">
          <label class="filter-item">
            <span>报告号（旧客户端按号查原档案）</span>
            <input v-model="reportNo" data-testid="legacy-report-no" placeholder="例如 R7" />
          </label>
          <button class="btn primary" data-testid="legacy-query" type="submit" :disabled="legacyLoading">
            {{ legacyLoading ? '查询中…' : '旧接口查询' }}
          </button>
        </form>

        <p v-if="legacyReport" class="legacy-query-meta" data-testid="legacy-query-meta">
          旧接口返回 {{ legacyReport.total }} 条原档案，接口模式：{{ legacyReport.interface_mode }}
        </p>

        <div class="backup-list">
          <article
            v-for="b in windowData.backups"
            :key="b.id"
            class="backup-card"
            :class="`state-${b.核验状态}`"
            :data-testid="`backup-card-${b.id}`"
          >
            <div class="backup-head">
              <strong class="backup-code">{{ b.备份编号 }}</strong>
              <span class="verify-badge" :class="verifyClass(b.核验状态)" :data-testid="`backup-status-${b.id}`">
                {{ b.核验状态 }}
              </span>
              <span class="role-tag" :data-testid="`backup-role-${b.id}`">{{ roleLabel(b.role) }}</span>
            </div>
            <div class="backup-meta">
              <span><label>报告号</label>{{ b.报告编号 }}</span>
              <span><label>原借阅号</label>{{ b.原借阅号 }}</span>
              <span><label>库位</label>{{ b.库位 }}</span>
              <span><label>绑定版本</label>{{ b.绑定版本号 || '—（不得默认当前版本）' }}</span>
            </div>
            <div v-if="(b.图纸编号清单 || []).length" class="backup-drawings">
              <span v-for="d in b.图纸编号清单" :key="d" class="drawing-chip small">{{ d }}</span>
            </div>
            <div class="backup-actions">
              <button class="link" :data-testid="`legacy-detail-${b.id}`" type="button" @click="loadLegacyDetail(b)">
                旧接口查详情
              </button>
              <button
                v-if="b.role === 'confirmable_source'"
                class="link"
                :data-testid="`read-receipt-${b.id}`"
                type="button"
                @click="loadReceipt(b.回执编号)"
              >
                读归档回执历史图纸
              </button>
              <button
                v-if="b.role === 'supplement_candidate' && b.核验状态 === '待核'"
                class="link accent-link"
                :data-testid="`open-supplement-${b.id}`"
                type="button"
                @click="openSupplement(b)"
              >
                库管补交图纸编号
              </button>
              <button
                v-if="b.核验状态 === '已确认'"
                class="link accent-link"
                :data-testid="`open-retrieve-${b.id}`"
                type="button"
                @click="openRetrieve(b)"
              >
                按原借阅号接出
              </button>
              <button
                v-if="b.核验状态 === '已接出'"
                class="link"
                type="button"
                @click="openRetrieve(b)"
              >
                查看接出凭证
              </button>
            </div>
          </article>
        </div>

        <!-- 旧接口备份详情（含刷新，待核不变化） -->
        <div v-if="legacyDetail" class="result-box" data-testid="legacy-detail-box">
          <div class="result-head">
            <h4>旧接口备份详情 — {{ legacyDetail.备份编号 }}</h4>
            <button class="btn" data-testid="refresh-legacy-detail" type="button" @click="refreshLegacyDetail">
              刷新详情
            </button>
          </div>
          <dl class="detail-dl">
            <div><dt>核验状态</dt><dd><span class="verify-badge" :class="verifyClass(legacyDetail.核验状态)">{{ legacyDetail.核验状态 }}</span></dd></div>
            <div><dt>报告编号</dt><dd>{{ legacyDetail.报告编号 }}</dd></div>
            <div><dt>原借阅号</dt><dd>{{ legacyDetail.原借阅号 }}</dd></div>
            <div><dt>出处状态</dt><dd>{{ legacyDetail.出处状态 }}</dd></div>
            <div><dt>绑定版本</dt><dd>{{ legacyDetail.绑定版本号 || '待核，未绑定' }}</dd></div>
            <div><dt>补交图纸编号</dt><dd>{{ legacyDetail.补交图纸编号 || '—' }}</dd></div>
            <div><dt>回执编号</dt><dd>{{ legacyDetail.回执编号 || '—' }}</dd></div>
            <div><dt>库位</dt><dd>{{ legacyDetail.库位 }}</dd></div>
          </dl>
          <p class="query-note">{{ legacyDetail.query_note }}</p>
          <p v-if="legacyDetailMessage" :class="legacyDetailOk ? 'ok-text' : 'error-text'" data-testid="legacy-detail-message">
            {{ legacyDetailMessage }}
          </p>
        </div>

        <!-- 归档回执核对（可确认来源 / 新归档回执共用） -->
        <div v-if="receipt" class="result-box receipt-box" data-testid="receipt-box">
          <div class="result-head">
            <h4>归档回执 {{ receipt.回执编号 }} · 真实报告材料核对</h4>
            <button class="btn ghost" type="button" @click="receipt = null">关闭</button>
          </div>
          <dl class="detail-dl">
            <div><dt>回执类型</dt><dd>{{ receipt.回执类型 }}</dd></div>
            <div><dt>报告编号</dt><dd>{{ receipt.报告编号 }}</dd></div>
            <div><dt>当时报告版本</dt><dd>{{ receipt.当时报告版本 }}</dd></div>
            <div><dt>归档时间</dt><dd>{{ receipt.归档时间 }}</dd></div>
            <div><dt>归档人</dt><dd>{{ receipt.归档人 }}</dd></div>
            <div><dt>接收库</dt><dd>{{ receipt.接收库 }}</dd></div>
          </dl>
          <h5>实际关联的历史图纸（{{ (receipt.实际关联的历史图纸 || receipt.图纸编号清单 || []).length }} 张）</h5>
          <ul class="drawing-chips" data-testid="receipt-drawings">
            <li
              v-for="d in receipt.实际关联的历史图纸 || receipt.图纸编号清单 || []"
              :key="d"
              class="drawing-chip"
              :class="{ new: (receipt.新增图纸 || []).includes(d) }"
              :data-testid="`receipt-drawing-${d}`"
            >
              {{ d }}<em v-if="(receipt.新增图纸 || []).includes(d)">新增</em>
            </li>
          </ul>
          <h5>材料明细</h5>
          <table class="data-table compact">
            <thead><tr><th>名称</th><th>类型</th><th>数量</th><th>单位</th></tr></thead>
            <tbody>
              <tr v-for="(m, i) in receipt.材料明细 || []" :key="i">
                <td>{{ m.名称 }}</td><td>{{ m.类型 }}</td><td>{{ m.数量 }}</td><td>{{ m.单位 }}</td>
              </tr>
            </tbody>
          </table>
          <p class="query-note">{{ receipt.核对说明 }}</p>
        </div>

        <!-- 库管补交图纸编号 -->
        <div v-if="supplementTarget" class="result-box form-box supplement-box" data-testid="supplement-box">
          <h4>库管补交原始图纸编号 — {{ supplementTarget.备份编号 }}</h4>
          <p class="hint">
            旧回执
            <code>{{ supplementTarget.旧回执?.回执编号 }}</code>
            记载原始图纸编号：<code data-testid="supplement-hint">{{ supplementTarget.旧回执?.记载原始图纸编号 }}</code>
            ；系统将校验该编号在已记录归档版本中是否唯一。
          </p>
          <label class="form-field">
            <span>原始图纸编号</span>
            <input v-model="drawingNo" data-testid="drawing-no" placeholder="例如 R7-图-08" />
          </label>
          <label class="form-field">
            <span>库管操作人</span>
            <input v-model="operator" data-testid="supplement-operator" />
          </label>
          <div class="page-actions">
            <button class="btn primary" data-testid="submit-supplement" type="button" :disabled="submitting" @click="submitSupplement">
              {{ submitting ? '校验/补确认中…' : '补交并补确认' }}
            </button>
            <button class="btn ghost" type="button" @click="cancelSupplement">取消</button>
          </div>
          <p v-if="supplementMessage" :class="supplementOk ? 'ok-text' : 'error-text'" data-testid="supplement-message">
            {{ supplementMessage }}
          </p>
        </div>

        <!-- 原借阅号接出 -->
        <div v-if="retrieveTarget" class="result-box form-box retrieve-box" data-testid="retrieve-box">
          <h4>用原借阅号对照接出实际备份 — {{ retrieveTarget.备份编号 }}</h4>
          <p class="hint">登记原借阅号：<code>{{ retrieveTarget.原借阅号 }}</code>；仅已补确认的备份允许接出。</p>
          <label class="form-field">
            <span>原借阅号</span>
            <input v-model="borrowNo" data-testid="borrow-no" />
          </label>
          <label class="form-field">
            <span>库管操作人</span>
            <input v-model="retrieveOperator" />
          </label>
          <div class="page-actions">
            <button class="btn primary" data-testid="submit-retrieve" type="button" :disabled="retrieving" @click="submitRetrieve">
              {{ retrieving ? '对照接出中…' : '对照接出实际备份' }}
            </button>
            <button class="btn ghost" type="button" @click="retrieveTarget = null; actualBackup = null">关闭</button>
          </div>
          <p v-if="retrieveMessage" :class="retrieveOk ? 'ok-text' : 'error-text'" data-testid="retrieve-message">
            {{ retrieveMessage }}
          </p>
          <div v-if="actualBackup" class="actual-backup" data-testid="actual-backup">
            <h5>实际备份已接出（{{ actualBackup.报告版本 }}）</h5>
            <p class="ok-text">{{ actualBackup.核对结果 }}</p>
            <ul class="drawing-chips">
              <li v-for="d in actualBackup.图纸编号清单" :key="d" class="drawing-chip">{{ d }}</li>
            </ul>
            <table class="data-table compact">
              <thead><tr><th>名称</th><th>类型</th><th>数量</th><th>单位</th></tr></thead>
              <tbody>
                <tr v-for="(m, i) in actualBackup.材料清单" :key="i">
                  <td>{{ m.名称 }}</td><td>{{ m.类型 }}</td><td>{{ m.数量 }}</td><td>{{ m.单位 }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <!-- ================= 右：新 R7 签审归档（新窗口） ================= -->
      <section class="panel" data-testid="new-panel">
        <h3 class="panel-title">
          ② 新 R7 签审归档
          <code class="api-path">/api/migration/reports/R7/archive</code>
        </h3>

        <div v-if="windowData.new_report" class="version-card" data-testid="new-version-card">
          <div class="version-head">
            <strong class="version-code" data-testid="new-version-code">{{ windowData.new_report.版本号 }}</strong>
            <span class="verify-badge in-review" data-testid="new-signoff-status">{{ windowData.new_report.签审状态 }}</span>
          </div>
          <p class="version-name">{{ windowData.new_report.版本名称 }}</p>
          <p class="version-meta">
            明确报告版本：<code>{{ windowData.new_report.版本号 }}</code>
            ｜ 当前签审环节：{{ windowData.new_report.当前签审环节 }}
          </p>
          <h5>新版图纸清单（{{ windowData.new_report.图纸编号清单.length }} 张，高亮为新增）</h5>
          <ul class="drawing-chips" data-testid="new-drawing-list">
            <li
              v-for="d in windowData.new_report.图纸编号清单"
              :key="d"
              class="drawing-chip"
              :class="{ new: windowData.new_report.新增图纸.includes(d) }"
              :data-testid="`new-drawing-${d}`"
            >
              {{ d }}<em v-if="windowData.new_report.新增图纸.includes(d)">新增</em>
            </li>
          </ul>
          <div class="page-actions">
            <button
              class="btn primary archive-btn"
              data-testid="archive-new-r7"
              type="button"
              :disabled="archiving || newArchived"
              @click="archiveNew"
            >
              {{ archiving ? '归档确认中…' : newArchived ? '新版已归档（回执可查）' : '确认归档新版 R7（出具归档回执）' }}
            </button>
          </div>
          <p v-if="archiveMessage" :class="archiveOk ? 'ok-text' : 'error-text'" data-testid="archive-message">
            {{ archiveMessage }}
          </p>
          <div v-if="lastArchiveReceipt" class="result-box receipt-box inline-receipt" data-testid="new-archive-receipt">
            <div class="result-head">
              <h4>归档回执 {{ lastArchiveReceipt.回执编号 }}</h4>
              <button class="btn" data-testid="verify-in-old-client" type="button" @click="loadReceipt(lastArchiveReceipt.回执编号)">
                在旧客户端核对真实报告材料
              </button>
            </div>
            <p class="query-note">{{ lastArchiveReceipt.核对说明 }}</p>
            <ul class="drawing-chips">
              <li v-for="d in lastArchiveReceipt.图纸编号清单" :key="d" class="drawing-chip" :class="{ new: lastArchiveReceipt.新增图纸.includes(d) }">
                {{ d }}<em v-if="lastArchiveReceipt.新增图纸.includes(d)">新增</em>
              </li>
            </ul>
          </div>
        </div>

        <h4 class="section-heading">已记录归档版本（图号唯一性校验依据）</h4>
        <div class="table-scroll">
          <table class="data-table compact" data-testid="versions-table">
            <thead>
              <tr><th>报告编号</th><th>明确版本号</th><th>归档状态</th><th>图纸数</th><th>图纸编号</th></tr>
            </thead>
            <tbody>
              <tr v-for="v in windowData.recorded_versions" :key="v.id" :data-testid="`version-row-${v.id}`">
                <td>{{ v.报告编号 }}</td>
                <td><strong>{{ v.版本号 }}</strong></td>
                <td><span class="verify-badge" :class="v.归档状态 === '已归档' ? 'confirmed' : 'in-review'">{{ v.归档状态 }}</span></td>
                <td>{{ v.图纸编号清单.length }}</td>
                <td class="drawings-cell">{{ v.图纸编号清单.join('、') }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <h4 class="section-heading">切换窗口事件留痕</h4>
        <ol class="event-log" data-testid="event-log">
          <li v-for="e in windowData.events" :key="e.id" :data-testid="`event-${e.id}`">
            <time>{{ e.at }}</time>
            <span class="event-actor">{{ e.actor }}</span>
            <span class="event-msg">{{ e.message }}</span>
          </li>
        </ol>
      </section>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { migrationApi } from '@/api/archive-migration'

const loading = ref(false)
const globalError = ref('')
const windowData = ref<Record<string, any>>({
  window: {},
  interface: {},
  new_report: null,
  recorded_versions: [],
  backups: [],
  receipts: [],
  archives: [],
  events: [],
  summary: {},
})

const reportNo = ref('R7')
const legacyLoading = ref(false)
const legacyReport = ref<Record<string, any> | null>(null)
const legacyDetail = ref<Record<string, any> | null>(null)
const legacyDetailMessage = ref('')
const legacyDetailOk = ref(true)

const receipt = ref<Record<string, any> | null>(null)

const supplementTarget = ref<Record<string, any> | null>(null)
const drawingNo = ref('')
const operator = ref('库管（王库管）')
const submitting = ref(false)
const supplementMessage = ref('')
const supplementOk = ref(false)

const retrieveTarget = ref<Record<string, any> | null>(null)
const borrowNo = ref('')
const retrieveOperator = ref('库管（王库管）')
const retrieving = ref(false)
const retrieveMessage = ref('')
const retrieveOk = ref(false)
const actualBackup = ref<Record<string, any> | null>(null)

const archiving = ref(false)
const archiveMessage = ref('')
const archiveOk = ref(false)
const lastArchiveReceipt = ref<Record<string, any> | null>(null)

const summary = computed(() => windowData.value.summary || {})
const mode = computed<string>(() => String(windowData.value.interface?.mode || 'cutover'))
const modeLabel = computed(() => windowData.value.interface?.label || '新旧并行切换中')
const MODE_CLASS: Record<string, string> = {
  legacy: 'mode-legacy',
  cutover: 'mode-cutover',
  new: 'mode-new',
}
const modeClass = computed(() => MODE_CLASS[mode.value] || 'mode-cutover')
const newArchived = computed(() => (windowData.value.archives || []).length > 0)

function verifyClass(status: string): string {
  if (status === '待核') return 'pending'
  if (status === '已确认') return 'confirmed'
  if (status === '已接出') return 'checked-out'
  if (status === '已归档') return 'confirmed'
  if (status === '签审中') return 'in-review'
  return ''
}

function roleLabel(role: string): string {
  return {
    confirmable_source: '可确认来源',
    supplement_candidate: '待补证老包',
    acceptance_pending: '验收待核包',
  }[role] || role
}

async function loadWindow(): Promise<void> {
  loading.value = true
  globalError.value = ''
  try {
    windowData.value = await migrationApi.window(reportNo.value || 'R7')
    const archives = windowData.value.archives || []
    if (archives.length && !lastArchiveReceipt.value) {
      lastArchiveReceipt.value = archives[archives.length - 1]?.回执视图 || null
    }
  } catch (error) {
    globalError.value = error instanceof Error ? error.message : '切换窗口数据读取失败'
  } finally {
    loading.value = false
  }
}

async function reloadAll(): Promise<void> {
  await loadWindow()
  if (legacyReport.value) await legacyQuery()
  if (legacyDetail.value) await refreshLegacyDetail()
}

async function legacyQuery(): Promise<void> {
  legacyLoading.value = true
  try {
    legacyReport.value = await migrationApi.legacyByReport(reportNo.value || 'R7')
  } catch (error) {
    globalError.value = error instanceof Error ? error.message : '旧接口查询失败'
  } finally {
    legacyLoading.value = false
  }
}

async function loadLegacyDetail(b: Record<string, any>): Promise<void> {
  legacyDetailMessage.value = ''
  try {
    legacyDetail.value = await migrationApi.legacyBackup(b.备份编号 || b.id)
    legacyDetailOk.value = true
    legacyDetailMessage.value = '旧接口只读详情已加载；再次刷新不会改变待核状态。'
  } catch (error) {
    legacyDetail.value = null
    legacyDetailOk.value = false
    legacyDetailMessage.value = error instanceof Error ? error.message : '旧接口详情查询失败'
  }
}

async function refreshLegacyDetail(): Promise<void> {
  if (!legacyDetail.value) return
  await loadLegacyDetail(legacyDetail.value)
  if (legacyDetail.value?.核验状态 === '待核') {
    legacyDetailOk.value = true
    legacyDetailMessage.value = '刷新完成：事项仍为「待核」，查询未触发任何绑定。'
  }
}

async function loadReceipt(receiptNo: string): Promise<void> {
  try {
    receipt.value = await migrationApi.legacyReceipt(receiptNo)
  } catch (error) {
    globalError.value = error instanceof Error ? error.message : '回执读取失败'
  }
}

function openSupplement(b: Record<string, any>): void {
  supplementTarget.value = b
  drawingNo.value = b.旧回执?.记载原始图纸编号 || ''
  supplementMessage.value = ''
  supplementOk.value = false
}

function cancelSupplement(): void {
  supplementTarget.value = null
  supplementMessage.value = ''
}

async function submitSupplement(): Promise<void> {
  if (!supplementTarget.value) return
  submitting.value = true
  supplementMessage.value = ''
  try {
    const result = await migrationApi.supplement(
      supplementTarget.value.备份编号 || supplementTarget.value.id,
      drawingNo.value,
      operator.value,
    )
    supplementOk.value = result.ok === true
    supplementMessage.value = result.message || (result.ok ? '补确认完成' : '补确认被拒绝')
    if (result.ok) {
      await loadWindow()
      const updated = windowData.value.backups.find(
        (b: Record<string, any>) => b.id === supplementTarget.value?.id,
      )
      if (updated) supplementTarget.value = updated
    }
  } catch (error) {
    supplementOk.value = false
    supplementMessage.value = error instanceof Error ? error.message : '补交失败'
  } finally {
    submitting.value = false
  }
}

function openRetrieve(b: Record<string, any>): void {
  retrieveTarget.value = b
  borrowNo.value = b.原借阅号 || ''
  actualBackup.value = null
  retrieveMessage.value = ''
  retrieveOk.value = false
}

async function submitRetrieve(): Promise<void> {
  if (!retrieveTarget.value) return
  retrieving.value = true
  retrieveMessage.value = ''
  try {
    const result = await migrationApi.retrieve(
      retrieveTarget.value.备份编号 || retrieveTarget.value.id,
      borrowNo.value,
      retrieveOperator.value,
    )
    retrieveOk.value = result.ok === true
    retrieveMessage.value = result.message || (result.ok ? '接出成功' : '接出被拒绝')
    if (result.ok) {
      actualBackup.value = (result as any).actual_backup || null
      await loadWindow()
      const updated = windowData.value.backups.find(
        (b: Record<string, any>) => b.id === retrieveTarget.value?.id,
      )
      if (updated) retrieveTarget.value = updated
    }
  } catch (error) {
    retrieveOk.value = false
    retrieveMessage.value = error instanceof Error ? error.message : '接出失败'
  } finally {
    retrieving.value = false
  }
}

async function archiveNew(): Promise<void> {
  archiving.value = true
  archiveMessage.value = ''
  try {
    const result = await migrationApi.archiveNew(reportNo.value || 'R7', '归档员·陈档')
    archiveOk.value = result.ok === true
    archiveMessage.value = result.message || (result.ok ? '归档成功' : '归档被拒绝')
    if (result.ok) {
      lastArchiveReceipt.value = (result as any).receipt || null
      await loadWindow()
    }
  } catch (error) {
    archiveOk.value = false
    archiveMessage.value = error instanceof Error ? error.message : '归档失败'
  } finally {
    archiving.value = false
  }
}

async function switchMode(next: string): Promise<void> {
  globalError.value = ''
  try {
    const result =
      next === 'legacy'
        ? await migrationApi.rollback('调度员')
        : await migrationApi.switchMode(next, '迁移调度')
    if (result.ok) {
      await loadWindow()
    } else {
      globalError.value = result.message || '接口切换失败'
    }
  } catch (error) {
    globalError.value = error instanceof Error ? error.message : '接口切换失败'
  }
}

onMounted(() => {
  void loadWindow()
})
</script>

<style scoped>
.migration-page { max-width: 1480px; }
.mode-actions { align-items: center; flex-wrap: wrap; gap: 8px; }
.mode-badge {
  display: inline-block; padding: 6px 12px; border-radius: 999px; font-size: 12px; font-weight: 700;
  border: 1px solid var(--border, #cfdbd5); background: #fff; color: #344e40;
}
.mode-badge.mode-legacy { background: #e7f0ec; color: #163e32; border-color: #708c70; }
.mode-badge.mode-cutover { background: #fdf3e3; color: #92400e; border-color: #d9a441; }
.mode-badge.mode-new { background: #e8f0fe; color: #1e40af; border-color: #7aa2f7; }

.stat-value.pending { color: #b45309; }
.stat-value.confirmed { color: #175849; }

.cutover-grid {
  display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr); gap: 16px; align-items: start;
}
.panel {
  background: #fff; border: 1px solid var(--border, #cfdbd5); border-radius: 12px; padding: 16px;
  box-shadow: 0 1px 3px rgb(23 60 50 / 6%);
}
.panel-title { margin: 0 0 12px; font-size: 17px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.api-path { font-size: 11px; font-weight: 400; color: var(--muted, #50665e); background: #eef3ef; padding: 2px 8px; border-radius: 6px; }

.legacy-query-bar { margin: 0 0 10px; padding: 12px; }
.legacy-query-meta { font-size: 12px; color: var(--muted, #50665e); margin: 0 0 10px; }

.backup-list { display: flex; flex-direction: column; gap: 10px; }
.backup-card { border: 1px solid var(--border, #cfdbd5); border-left-width: 4px; border-radius: 10px; padding: 12px; background: #fbfdfb; }
.backup-card.state-待核 { border-left-color: #d9a441; background: #fffdf6; }
.backup-card.state-已确认 { border-left-color: #2f9e6e; }
.backup-card.state-已接出 { border-left-color: #2563eb; background: #f7faff; }
.backup-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.backup-code { font-size: 14px; }
.role-tag { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: #eef3ef; color: #344e40; }
.verify-badge { display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; }
.verify-badge.pending { background: #fef3c7; color: #92400e; }
.verify-badge.confirmed { background: #dcfce7; color: #166534; }
.verify-badge.checked-out { background: #dbeafe; color: #1e40af; }
.verify-badge.in-review { background: #fee2e2; color: #991b1b; }

.backup-meta { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 4px 12px; font-size: 12px; color: #374151; }
.backup-meta label { display: block; font-size: 11px; color: var(--muted, #50665e); }
.backup-drawings { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 8px; }
.backup-actions { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 10px; }
.accent-link { font-weight: 700; }

.result-box { margin-top: 14px; border: 1px solid var(--border, #cfdbd5); border-radius: 10px; padding: 14px; background: #f8faf8; }
.result-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.result-box h4 { margin: 0 0 10px; font-size: 15px; }
.result-box h5 { margin: 12px 0 6px; font-size: 13px; }
.detail-dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 6px 16px; margin: 0; }
.detail-dl div { display: flex; gap: 8px; font-size: 13px; }
.detail-dl dt { color: var(--muted, #50665e); min-width: 84px; flex-shrink: 0; }
.detail-dl dd { margin: 0; }
.query-note { font-size: 12px; color: var(--muted, #50665e); margin: 10px 0 0; }

.drawing-chips { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
.drawing-chip {
  display: inline-flex; align-items: center; gap: 4px; font-size: 12px; padding: 3px 10px;
  border-radius: 999px; background: #eef3ef; border: 1px solid var(--border, #cfdbd5); color: #234;
}
.drawing-chip.small { font-size: 11px; padding: 1px 8px; }
.drawing-chip.new { background: #fde8e8; border-color: #f0a8a8; color: #991b1b; font-weight: 700; }
.drawing-chip em { font-style: normal; font-size: 10px; background: #dc2626; color: #fff; border-radius: 6px; padding: 0 5px; }

.compact th, .compact td { padding: 6px 8px; font-size: 12px; }
.form-box .hint { font-size: 12px; color: #374151; background: #fff; border: 1px dashed var(--border, #cfdbd5); border-radius: 8px; padding: 8px 10px; }
.form-field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; font-size: 12px; color: var(--muted, #50665e); }
.form-field input { font: inherit; border: 1px solid #9eafa4; border-radius: 6px; padding: 8px; }
.ok-text { color: #166534; font-size: 13px; font-weight: 600; }
.error-text { color: #b42318; font-size: 13px; font-weight: 600; }
.global-error { margin: 0 0 12px; }

.actual-backup { margin-top: 12px; border-top: 1px solid var(--border, #cfdbd5); padding-top: 10px; }
.inline-receipt { background: #f4f9f6; }

.version-card { border: 1px solid var(--border, #cfdbd5); border-radius: 10px; padding: 14px; background: linear-gradient(180deg, #fbfdfb, #f4f9f6); }
.version-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.version-code { font-size: 18px; color: #163e32; font-family: 'IBM Plex Mono', monospace; }
.version-name { margin: 6px 0; font-size: 14px; font-weight: 600; }
.version-meta { font-size: 12px; color: var(--muted, #50665e); margin: 0 0 8px; }
.archive-btn { margin-top: 12px; min-height: 42px; }
.section-heading { margin: 18px 0 8px; font-size: 15px; }
.drawings-cell { font-size: 11px; color: #4b5563; min-width: 16em; }

.event-log { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; max-height: 320px; overflow-y: auto; }
.event-log li { display: grid; grid-template-columns: 140px 64px 1fr; gap: 8px; font-size: 12px; padding: 8px 10px; background: #f8faf8; border: 1px solid var(--border, #cfdbd5); border-radius: 8px; }
.event-log time { color: var(--muted, #50665e); font-family: monospace; }
.event-actor { color: #175849; font-weight: 700; }
.event-msg { color: #1f2937; line-height: 1.5; }

@media (max-width: 1100px) {
  .cutover-grid { grid-template-columns: 1fr; }
}
@media (max-width: 640px) {
  .event-log li { grid-template-columns: 1fr; gap: 2px; }
  .mode-actions .btn { width: 100%; }
}
</style>

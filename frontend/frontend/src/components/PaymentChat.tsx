import { useEffect, useId, useRef, useState, type ComponentRef, type ReactNode } from 'react';
import {
  ActivityIndicator,
  Image,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { AudioModule, RecordingPresets, setAudioModeAsync, useAudioRecorder, useAudioRecorderState } from 'expo-audio';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { DemoApiError, demoRequest, getDemoDocument, transcribeSpeech } from '../api/demo';
import { Images, SvgIcons } from '../assets/apkAssets';
import { C } from '../styles';
import { Fonts } from '../theme/fonts';

type OpenDocument = (id: number) => void;

type ChatProps = {
  visible: boolean;
  onClose: () => void;
  onOpenDocument: OpenDocument;
  clientId: number;
  recipientCheckRequest: number;
};

type Trace = { trace_id: string; version: number };
type Choice = { id: string; label: string };
type Transaction = {
  document_id: number;
  execution_date: string | null;
  amount_cents: number | null;
  recipient_name: string | null;
  purpose: string | null;
};
type PaymentStatus = {
  document_id: number | null;
  message: string;
  next_step?: string | null;
};
type Duplicate = {
  document_id: number;
  document_date: string | null;
  status_date?: string | null;
  status_id: number;
  status_name: string;
};
type Draft = {
  id: string;
  trace_id: string;
  version: number;
  stage: string;
  expires_at: number;
  bank_status: number | null;
  business_description: string | null;
  document_id: number | null;
  payment_status?: PaymentStatus | null;
  duplicate?: Duplicate;
  actions: string[];
  payment: {
    account: string;
    amount_cents: number;
    reserve_cents: number;
    balance_cents: number;
    payer_name: string;
    payer_unp: string | null;
    recipient_name: string;
    recipient_unp: string;
    recipient_account: string;
    recipient_bic: string;
    recipient_bank_name: string | null;
    purpose: string;
    source_document_id: number | null;
  };
};
type Challenge = { code: string; expires_at: number };
type Calculation = {
  balance_cents?: number;
  amount_cents?: number;
  reserve_cents?: number;
  after_cents?: number;
};
type ProjectionRow = {
  date: string;
  kind: string;
  amount_cents: number;
  balance_cents: number;
  source: string;
  label?: string;
  document_id?: number;
};
type Projection = {
  trajectory: ProjectionRow[];
  minimum_balance_cents: number;
  horizon_balance_cents: number;
  first_zero_shortfall_date: string | null;
  first_reserve_shortfall_date: string | null;
  zero_shortfall_cents?: number;
  reserve_shortfall_cents?: number;
};
type PlanEvent = {
  id: string;
  date: string;
  amount_cents: number;
  kind: 'expense' | 'receipt';
  label?: string;
  recurrence?: { frequency: string; interval: number; series_id?: string };
};
type PeriodBucket = {
  label: string;
  start_date: string;
  end_date: string;
  opening_balance_cents: number;
  expenses_cents: number;
  receipts_cents: number;
  closing_balance_cents: number;
  events_count: number;
};
type PlanFrequency = 'once' | 'daily' | 'weekly' | 'biweekly' | 'monthly' | 'every_n_days';
type ForecastAction =
  | { operation: 'compare'; date: string; amount_cents: number }
  | { operation: 'prepare'; recipient_id: string; purpose: string; amount_cents: number }
  | { operation: 'update'; event_id: string; date: string; amount_cents: number }
  | { operation: 'remove'; event_id: string }
  | {
      operation: 'add';
      kind: 'expense' | 'receipt';
      date: string;
      end_date?: string;
      amount_cents: number;
      frequency: PlanFrequency;
      interval_days?: number;
      occurrences?: number;
      label?: string;
    }
  | { operation: 'clear_plan'; series_id?: string };
type Forecast = {
  today?: string;
  payment_day?: string | null;
  horizon?: string | null;
  horizon_balance_cents?: number;
  base_horizon_balance_cents?: number;
  known_expenses_cents?: number;
  planned_receipts_cents?: number;
  net_planned_cents?: number;
  period_breakdown?: PeriodBucket[];
  minimum_balance_cents?: number;
  baseline_zero_shortfall_cents?: number;
  baseline_reserve_shortfall_cents?: number;
  hold_link_unknown?: boolean;
  zero_shortfall_cents?: number;
  reserve_shortfall_cents?: number;
  max_payment_cents?: number | null;
  first_zero_shortfall_date?: string | null;
  first_reserve_shortfall_date?: string | null;
  calendar_status?: string;
  events?: { date: string; amount_cents: number; source: string; kind?: string; document_id?: number }[];
  recurring_estimates?: {
    date: string;
    amount_cents: number;
    recipient_name: string | null;
    source_documents: { document_id: number; execution_date: string }[];
  }[];
  recurring_status?: 'proposed' | 'included';
  trajectory?: ProjectionRow[];
  conditional?: Projection | null;
  plan_events?: PlanEvent[];
  forecast_account?: string;
  forecast_recipients?: Choice[];
  comparison?: {
    date: string;
    amount_cents: number;
    today: Projection;
    later: Projection;
    conditional_today?: Projection | null;
    conditional_later?: Projection | null;
  };
};
type AuditEntry = Calculation & Pick<Forecast, 'today' | 'payment_day' | 'horizon' | 'horizon_balance_cents' | 'base_horizon_balance_cents'
  | 'calendar_status' | 'trajectory' | 'conditional'> & {
  event?: string;
  version?: number;
  operation?: string;
  at?: number;
  status?: number;
  http_status?: number;
  code?: string;
  source_document_id?: number;
  document_id?: number;
  execution_date?: string;
  bank_status?: number;
  account?: string;
  observed_at?: string;
  historical_account?: string;
  directory?: { recipient_id: string | number; account: string }[];
  model?: string;
  referenced_turns?: number[];
  changes?: string[];
  steps?: string[];
  context_window_tokens?: number;
};
type ReasoningChain = {
  mode: 'recall' | 'modify';
  context_window_tokens: number;
  context_memory_mb?: number;
  history_turns_count: number;
  referenced_turns: number[];
  referenced_summaries?: { turn_number: number; trace_id: string; summary: string }[];
  changes?: string[];
  steps: string[];
  source?: string;
};
type Explanation = { trace_id: string; summary?: string; facts: AuditEntry[]; events: AuditEntry[]; payment_status?: PaymentStatus };
type ChatData = Calculation & Forecast & Partial<Explanation> & {
  account?: string;
  observed_at?: string;
  options?: Choice[];
  transactions?: Transaction[];
  source_document_id?: number;
  historical_account?: string;
  directory?: { recipient_id: string | number; account: string }[];
  bic_comparison?: string;
  draft?: Draft;
  recipient?: { name: string; unp: string; account: string; bic: string; bank: string | null };
  reasoning_chain?: ReasoningChain;
  recalled_turns?: number[];
};
type Response = {
  trace_id: string | null;
  version?: number;
  state: string;
  message: string;
  data: ChatData;
  can_continue?: boolean;
  actions: { type: string; document_id?: number }[];
};
type Turn = { label: string; reply: Response };
type ChatCommand =
  | { message: string; trace?: Trace; draft?: Pick<Draft, 'id' | 'version'>; label?: string }
  | { choice: Choice; trace: Trace }
  | { forecast: ForecastAction; trace: Trace; label: string }
  | { sample: number; label: string; intent: 'repeat' | 'find' | 'conflict' };

const primaryProfile = 2000000020;
const moneyFormat = new Intl.NumberFormat('ru-BY', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const dayFormat = new Intl.DateTimeFormat('ru-BY', { dateStyle: 'short', timeZone: 'Europe/Minsk' });
const timeFormat = new Intl.DateTimeFormat('ru-BY', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Minsk' });
const momentFormat = new Intl.DateTimeFormat('ru-BY', { dateStyle: 'short', timeStyle: 'short', timeZone: 'Europe/Minsk' });
const money = (cents: number) => `${moneyFormat.format(cents / 100)} BYN`;
const day = (value: string) => dayFormat.format(new Date(value));
const time = (value: number) => timeFormat.format(value * 1000);
const errorMessage = (error: unknown) => error instanceof Error ? error.message : 'Запрос не выполнен. Попробуйте ещё раз.';
const isSessionError = (error: unknown) => error instanceof DemoApiError && [401, 404].includes(error.status);
const draftPath = (draft: Draft) => `/api/drafts/${draft.id}`;
const isOpenDraft = (draft: Draft) => ['awaiting_confirmation', 'awaiting_code'].includes(draft.stage);

function Action({
  label, onPress, icon, variant = 'subtle', disabled = false, expanded, selected, accessibilityLabel,
}: {
  label: string;
  onPress: () => void;
  icon?: keyof typeof Ionicons.glyphMap;
  variant?: 'subtle' | 'primary' | 'outline';
  disabled?: boolean;
  expanded?: boolean;
  selected?: boolean;
  accessibilityLabel?: string;
}) {
  const color = variant === 'primary' ? C.white : colors.teal;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ disabled, expanded, selected }}
      onPress={onPress}
      disabled={disabled}
      style={({ pressed }) => [s.action, s[variant], pressed && s.pressed, disabled && s.disabled]}
    >
      {icon && <Ionicons name={icon} size={16} color={color} accessible={false} />}
      <Text style={[s.actionText, { color }]}>{label}</Text>
    </Pressable>
  );
}

function Card({ children, tone }: { children: ReactNode; tone?: 'warning' | 'accent' }) {
  return <View style={[s.card, tone === 'warning' && s.warningCard, tone === 'accent' && s.accentCard]}>{children}</View>;
}

function Field({ label, value }: { label: string; value?: string | number | null }) {
  if (value === undefined || value === null || value === '') return null;
  return (
    <View style={s.field}>
      <Text style={s.small}>{label}</Text>
      <Text style={s.fieldValue} selectable>{value}</Text>
    </View>
  );
}

function Amount({ label, cents }: { label: string; cents?: number }) {
  if (cents === undefined) return null;
  return <Field label={label} value={money(cents)} />;
}

function CalculationFields({ data }: { data: Calculation }) {
  return (
    <>
      <Amount label="Доступно сейчас" cents={data.balance_cents} />
      <Amount label="Сумма расхода" cents={data.amount_cents} />
      <Amount label="После расхода" cents={data.after_cents} />
      <Amount label="Заданный резерв" cents={data.reserve_cents} />
    </>
  );
}

function Source({ id, onOpen, label = 'Открыть в документах' }: { id?: number | null; onOpen: OpenDocument; label?: string }) {
  if (id == null) return null;
  return <Action label={label} icon="document-text-outline" onPress={() => onOpen(id)} />;
}

const forecastSources: Record<string, string> = {
  user: 'План из чата',
  user_expense: 'План из чата',
  user_receipt: 'Ожидаемое поступление',
  expected_receipt: 'Ожидаемое поступление',
  assumed_repeat: 'Допущение по истории',
  estimated_recurring: 'Оценка регулярного списания',
  new_payment: 'Предполагаемая оплата',
  balance: 'Доступный остаток',
  bank_balance: 'Доступный остаток',
};

function forecastSource(kind: string | undefined, source: string) {
  if (kind === 'opening') return 'Доступный остаток';
  if (kind === 'new_payment') return 'Предполагаемая оплата';
  if (kind === 'receipt') return 'Ожидаемое поступление';
  return forecastSources[source] ?? 'Плановое списание';
}

function Trajectory({ rows, onOpen }: { rows: ProjectionRow[]; onOpen?: OpenDocument }) {
  return (
    <View style={s.timeline}>
      {rows.map((row, i) => (
        <View key={i} style={s.timelineRow}>
          <View style={[s.timelineDot, row.balance_cents < 0 && s.dangerDot]} />
          <View style={s.flex}>
            <Text style={s.small}>{day(row.date)} · {forecastSource(row.kind, row.source)}{row.label ? ` · ${row.label}` : ''}</Text>
            {row.kind !== 'opening' && (
              <Text style={s.small}>{row.kind === 'receipt' ? '+' : '−'}{money(Math.abs(row.amount_cents))}</Text>
            )}
            {onOpen && <Source id={row.document_id} onOpen={onOpen} label="Открыть исходный платёж" />}
          </View>
          <Text style={s.fieldValue}>{money(row.balance_cents)}</Text>
        </View>
      ))}
    </View>
  );
}

function positiveCents(text: string) {
  const amount = text.trim().replace(/\s/g, '').replace(',', '.');
  if (!/^\d+(?:\.\d{1,2})?$/.test(amount)) return undefined;
  const [whole, fraction = ''] = amount.split('.');
  const cents = Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
  return cents > 0 && cents <= 10 ** 14 ? cents : undefined;
}

function isCalendarDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(value);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

function ForecastInput({ label, value, onChange, busy, error, decimal, placeholder }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  busy: boolean;
  error?: string;
  decimal?: boolean;
  placeholder?: string;
}) {
  const errorId = useId();
  return (
    <View style={s.field}>
      <Text style={s.small}>{label}</Text>
      <TextInput
        accessibilityLabel={label}
        accessibilityHint={Platform.OS === 'web' ? undefined : error}
        {...(Platform.OS === 'web' ? { 'aria-invalid': Boolean(error), 'aria-describedby': error ? errorId : undefined } : {})}
        value={value}
        onChangeText={onChange}
        editable={!busy}
        inputMode={decimal ? 'decimal' : 'text'}
        placeholder={placeholder}
        placeholderTextColor={colors.muted}
        style={[s.codeInput, error && s.invalidInput]}
      />
      {error && <Text nativeID={errorId} accessibilityRole="alert" style={s.errorText}>{error}</Text>}
    </View>
  );
}

const planFrequencies: { id: PlanFrequency; label: string }[] = [
  { id: 'once', label: 'Разово' },
  { id: 'weekly', label: 'Каждую неделю' },
  { id: 'biweekly', label: 'Раз в 2 недели' },
  { id: 'monthly', label: 'Каждый месяц' },
  { id: 'every_n_days', label: 'Каждые N дней' },
];

function ForecastControls({ data, busy, onAction }: {
  data: ChatData;
  busy: boolean;
  onAction: (operation: ForecastAction, label: string) => void;
}) {
  const [mode, setMode] = useState<'prepare' | 'compare' | 'edit' | 'create'>();
  const [editing, setEditing] = useState<PlanEvent>();
  const [amount, setAmount] = useState('');
  const [date, setDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [kind, setKind] = useState<'expense' | 'receipt'>('expense');
  const [frequency, setFrequency] = useState<PlanFrequency>('once');
  const [intervalDays, setIntervalDays] = useState('7');
  const [occurrences, setOccurrences] = useState('4');
  const [planLabel, setPlanLabel] = useState('');
  const [recipient, setRecipient] = useState<Choice>();
  const [purpose, setPurpose] = useState('');
  const [checked, setChecked] = useState(false);
  const amountCents = positiveCents(amount);
  const canCompare = data.today && data.horizon && data.horizon > data.today;
  const canPrepare = data.max_payment_cents != null && data.max_payment_cents > 0;
  const purposeText = purpose.trim();
  const purposeError = !purposeText
    ? 'Укажите назначение платежа.'
    : [...purposeText].length > 210 ? 'Сократите назначение платежа до 210 символов.' : undefined;
  const dateError = !isCalendarDate(date)
    ? 'Укажите дату в формате ГГГГ-ММ-ДД.'
    : mode === 'compare' && data.today && data.horizon && (date <= data.today || date > data.horizon)
      ? 'Выберите дату после сегодняшней и в пределах горизонта.'
      : (mode === 'edit' || mode === 'create') && data.today && date < data.today ? 'Укажите сегодняшнюю или более позднюю дату.' : undefined;
  const endDateError = mode === 'create' && frequency !== 'once' && endDate.trim()
    ? (!isCalendarDate(endDate.trim())
      ? 'Укажите дату окончания в формате ГГГГ-ММ-ДД.'
      : endDate.trim() < date ? 'Дата окончания должна быть не раньше даты начала.' : undefined)
    : undefined;
  const parsedInterval = Number(intervalDays.trim());
  const intervalError = mode === 'create' && frequency === 'every_n_days'
    && (!Number.isInteger(parsedInterval) || parsedInterval < 1 || parsedInterval > 365)
    ? 'Укажите интервал от 1 до 365 дней.' : undefined;
  const parsedOccurrences = occurrences.trim() ? Number(occurrences.trim()) : undefined;
  const occurrencesError = mode === 'create' && frequency !== 'once' && !endDate.trim() && occurrences.trim()
    && (!Number.isInteger(parsedOccurrences) || (parsedOccurrences ?? 0) < 1 || (parsedOccurrences ?? 0) > 60)
    ? 'Укажите число повторов от 1 до 60.' : undefined;

  function openForm(next: 'prepare' | 'compare' | 'edit' | 'create', event?: PlanEvent) {
    setMode(next);
    setEditing(event);
    setChecked(false);
    setRecipient(undefined);
    setPurpose('');
    setKind('expense');
    setFrequency('once');
    setPlanLabel('');
    setIntervalDays('7');
    setOccurrences('4');
    const initialAmount = event?.amount_cents ?? (next === 'compare' ? data.amount_cents : undefined);
    setAmount(initialAmount ? (initialAmount / 100).toFixed(2).replace('.', ',') : '');
    setDate(event?.date ?? (next === 'compare' ? data.horizon ?? '' : data.today ?? ''));
    setEndDate(next === 'create' ? data.horizon ?? '' : '');
  }

  function submit() {
    setChecked(true);
    if (!amountCents) return;
    if (mode === 'prepare' && recipient && !purposeError) {
      onAction({ operation: 'prepare', recipient_id: recipient.id, amount_cents: amountCents, purpose: purposeText },
        `Подготовить ${money(amountCents)} · ${recipient.label}`);
    }
    if (mode === 'compare' && !dateError) {
      onAction({ operation: 'compare', date, amount_cents: amountCents }, `Сравнить оплату сегодня и ${day(date)}`);
    }
    if (mode === 'edit' && editing && !dateError) {
      onAction({ operation: 'update', event_id: editing.id, date, amount_cents: amountCents }, 'Сохранить событие плана');
    }
    if (mode === 'create' && !dateError && !endDateError && !intervalError && !occurrencesError) {
      const trimmedLabel = planLabel.trim();
      const trimmedEnd = endDate.trim();
      const freqLabel = planFrequencies.find((f) => f.id === frequency)?.label ?? '';
      onAction({
        operation: 'add',
        kind,
        date,
        amount_cents: amountCents,
        frequency,
        ...(frequency !== 'once' && trimmedEnd ? { end_date: trimmedEnd } : {}),
        ...(frequency === 'every_n_days' ? { interval_days: parsedInterval } : {}),
        ...(frequency !== 'once' && !trimmedEnd && parsedOccurrences ? { occurrences: parsedOccurrences } : {}),
        ...(trimmedLabel ? { label: trimmedLabel } : {}),
      }, `В план · ${money(amountCents)}${frequency !== 'once' ? ` (${freqLabel.toLowerCase()})` : ''}`);
      setMode(undefined);
    }
  }

  const form = mode && (
    <View style={s.conditional}>
      <Text style={s.cardTitle}>
        {mode === 'prepare'
          ? 'Параметры нового платежа'
          : mode === 'compare'
            ? 'Дата для сравнения'
            : mode === 'create'
              ? 'Создать плановое событие или серию'
              : 'Изменить событие плана'}
      </Text>
      {mode === 'create' && (
        <>
          <View style={s.field}>
            <Text style={s.small}>Тип события</Text>
            <View style={s.composerTools}>
              <Action label="Списание (расход)" selected={kind === 'expense'}
                variant={kind === 'expense' ? 'primary' : 'outline'}
                onPress={() => setKind('expense')} disabled={busy} />
              <Action label="Поступление (допущение)" selected={kind === 'receipt'}
                variant={kind === 'receipt' ? 'primary' : 'outline'}
                onPress={() => setKind('receipt')} disabled={busy} />
            </View>
          </View>
          <View style={s.field}>
            <Text style={s.small}>Периодичность</Text>
            <View style={s.composerTools}>
              {planFrequencies.map((item) => (
                <Action key={item.id} label={item.label} selected={frequency === item.id}
                  variant={frequency === item.id ? 'primary' : 'outline'}
                  onPress={() => setFrequency(item.id)} disabled={busy} />
              ))}
            </View>
          </View>
          <ForecastInput label="Название / назначение (необязательно)" value={planLabel}
            onChange={setPlanLabel} placeholder="Например, Аренда или ООО Бета" busy={busy} />
        </>
      )}
      {mode === 'prepare' && (
        <View style={s.field}>
          <Text style={s.small}>Получатель из справочника</Text>
          {data.forecast_recipients?.map((record) => (
            <Action key={record.id} label={record.label} selected={record.id === recipient?.id}
              variant={record.id === recipient?.id ? 'primary' : 'outline'} icon={record.id === recipient?.id ? 'checkmark' : undefined}
              onPress={() => setRecipient(record)} disabled={busy} />
          ))}
          {checked && !recipient && <Text accessibilityRole="alert" style={s.errorText}>Выберите получателя.</Text>}
        </View>
      )}
      {mode !== 'prepare' && (
        <ForecastInput label={mode === 'compare' ? 'Дата поздней оплаты' : mode === 'create' ? 'Дата начала' : 'Дата события'} value={date}
          onChange={setDate} placeholder="ГГГГ-ММ-ДД" busy={busy} error={checked ? dateError : undefined} />
      )}
      {mode === 'create' && frequency === 'every_n_days' && (
        <ForecastInput label="Повторять каждые N дней" value={intervalDays} onChange={setIntervalDays}
          busy={busy} decimal error={checked ? intervalError : undefined} />
      )}
      {mode === 'create' && frequency !== 'once' && (
        <>
          <ForecastInput label="До даты (необязательно)" value={endDate} onChange={setEndDate}
            placeholder="ГГГГ-ММ-ДД" busy={busy} error={checked ? endDateError : undefined} />
          {!endDate.trim() && (
            <ForecastInput label="Количество повторов (1–60)" value={occurrences} onChange={setOccurrences}
              busy={busy} decimal error={checked ? occurrencesError : undefined} />
          )}
        </>
      )}
      <ForecastInput label="Сумма, BYN" value={amount} onChange={setAmount} busy={busy} decimal
        error={checked && !amountCents ? 'Введите положительную сумму до 1 000 000 000 000 BYN с точностью до копеек.' : undefined} />
      {mode === 'prepare' && (
        <>
          <ForecastInput label="Назначение платежа" value={purpose} onChange={setPurpose} busy={busy}
            error={checked ? purposeError : undefined} />
          <Text style={s.small}>Проверим баланс, план и реквизиты. Для отправки понадобится подпись в новой карточке.</Text>
        </>
      )}
      {mode === 'compare' && <Text style={s.small}>Отложенная дата используется только в расчёте.</Text>}
      <View style={s.composerTools}>
        <Action label={mode === 'prepare' ? 'Проверить и подготовить' : mode === 'compare' ? 'Рассчитать обе даты' : mode === 'create' ? 'Добавить в план' : 'Сохранить'}
          onPress={submit} disabled={busy} variant="primary" icon="checkmark" />
        <Action label="Закрыть форму" onPress={() => { setMode(undefined); setEditing(undefined); }} disabled={busy} />
      </View>
    </View>
  );

  return (
    <>
      <View style={s.composerTools}>
        <Action label="Добавить в план" onPress={() => openForm('create')} disabled={busy}
          icon="add-circle-outline" variant="outline" expanded={mode === 'create'} />
        {canPrepare && !!data.forecast_recipients?.length && (
          <Action label="Подготовить платёж по прогнозу" onPress={() => openForm('prepare')} disabled={busy}
            icon="receipt-outline" variant="outline" expanded={mode === 'prepare'} />
        )}
        {canCompare && (
          <Action label="Сравнить сегодня и позже" onPress={() => openForm('compare')} disabled={busy}
            icon="calendar-outline" variant="outline" expanded={mode === 'compare'} />
        )}
      </View>
      {!!data.forecast_recipients?.length && !canPrepare && (
        <Text style={s.small}>
          {data.max_payment_cents === 0
            ? 'По учтённым списаниям сейчас нет суммы для нового платежа с этим резервом.'
            : 'Чтобы подготовить платёж из прогноза, уточните плановые расходы и предел платежа.'}
        </Text>
      )}
      {mode !== 'edit' && form}
      {!!data.plan_events?.length && (
        <View style={s.conditional}>
          <View style={s.composerTools}>
            <Text style={[s.cardTitle, s.flex]}>События плана по этому счёту</Text>
            <Action label="Очистить план" onPress={() => onAction({ operation: 'clear_plan' }, 'Очистить план')}
              disabled={busy} icon="trash-outline" variant="outline" />
          </View>
          {data.plan_events.map((event) => {
            const baseLabel = event.kind === 'receipt' ? 'Поступление · допущение' : 'Списание';
            const label = event.label ? `${baseLabel} · ${event.label}` : baseLabel;
            const details = `${day(event.date)} · ${money(event.amount_cents)}`;
            return (
              <View key={event.id} style={s.event}>
                <Field label={label} value={details} />
                <View style={s.composerTools}>
                  <Action label="Изменить" accessibilityLabel={`Изменить · ${details}`} onPress={() => openForm('edit', event)} disabled={busy}
                    icon="create-outline" expanded={editing?.id === event.id} />
                  <Action label="Удалить" accessibilityLabel={`Удалить · ${details}`}
                    onPress={() => onAction({ operation: 'remove', event_id: event.id }, `Удалить из плана · ${details}`)}
                    disabled={busy} icon="trash-outline" variant="outline" />
                </View>
                {mode === 'edit' && editing?.id === event.id && form}
              </View>
            );
          })}
        </View>
      )}

    </>
  );
}

function ComparisonProjection({ label, data }: { label: string; data: Projection }) {
  return (
    <View style={s.conditional}>
      <Text style={s.fieldValue}>{label}</Text>
      <Amount label="Минимальный остаток" cents={data.minimum_balance_cents} />
      <Amount label="Остаток к концу периода" cents={data.horizon_balance_cents} />
      <Field label="Первая нехватка средств" value={data.first_zero_shortfall_date ? day(data.first_zero_shortfall_date) : 'По учтённым событиям не выявлена'} />
      <Field label="Первое нарушение резерва" value={data.first_reserve_shortfall_date ? day(data.first_reserve_shortfall_date) : 'По учтённым событиям не выявлено'} />
    </View>
  );
}

function ForecastCard({ data, onOpen }: { data: ChatData; onOpen: OpenDocument }) {
  const calendarKnown = data.calendar_status ? data.calendar_status !== 'unavailable' : Boolean(data.events?.length);
  const afterLabel = data.payment_day && data.payment_day !== data.today
    ? `Остаток после расхода · ${day(data.payment_day)}`
    : data.amount_cents ? 'Сразу после предполагаемого расхода' : 'Доступный остаток';
  return (
    <Card tone="accent">
      <Text style={s.cardTitle}>{data.horizon ? `Прогноз до ${day(data.horizon)}` : 'Прогноз остатка'}</Text>
      <Field label="Счёт прогноза" value={data.forecast_account} />
      {data.after_cents !== undefined && <Text style={s.bigAmount}>{money(data.after_cents)}</Text>}
      <Text style={s.small}>{afterLabel}</Text>
      <Amount label="Доступно сейчас" cents={data.balance_cents} />
      <Amount label="Предполагаемый расход" cents={data.amount_cents} />
      <Amount label="Плановые списания" cents={data.known_expenses_cents || undefined} />
      <Amount label="Ожидаемые поступления (допущение)" cents={data.planned_receipts_cents || undefined} />
      <Amount label="Заданный резерв" cents={data.reserve_cents} />
      {calendarKnown && (
        <>
          <Amount label="Остаток к концу периода" cents={data.base_horizon_balance_cents ?? data.horizon_balance_cents} />
          <Amount label="Минимальный остаток" cents={data.minimum_balance_cents} />
          <Amount label="Предел платежа сегодня по известным списаниям" cents={data.max_payment_cents ?? undefined} />
          <Field label="Первая нехватка средств" value={data.first_zero_shortfall_date ? day(data.first_zero_shortfall_date) : undefined} />
          <Field label="Первое нарушение резерва" value={data.first_reserve_shortfall_date ? day(data.first_reserve_shortfall_date) : undefined} />
          <Amount label="Нехватка до нуля" cents={data.zero_shortfall_cents || undefined} />
          <Amount label="Нехватка до резерва" cents={data.reserve_shortfall_cents || undefined} />
          <Amount label="Нехватка до нуля без новой оплаты" cents={data.baseline_zero_shortfall_cents || undefined} />
          <Amount label="Нехватка до резерва без новой оплаты" cents={data.baseline_reserve_shortfall_cents || undefined} />
        </>
      )}
      {data.calendar_status === 'empty' && <Text style={s.small}>В заданном плане нет списаний на этот период.</Text>}
      {data.hold_link_unknown && <Text style={s.small}>Связь между планом и текущими банковскими резервами неизвестна.</Text>}
      {!!data.period_breakdown?.length && (
        <View style={s.conditional}>
          <Text style={s.cardTitle}>Бюджет по периодам</Text>
          {data.period_breakdown.map((bucket) => (
            <View key={bucket.start_date} style={s.timelineRow}>
              <View style={[s.timelineDot, bucket.closing_balance_cents < 0 && s.dangerDot]} />
              <View style={s.flex}>
                <Text style={s.small}>{bucket.label}</Text>
                {(bucket.expenses_cents > 0 || bucket.receipts_cents > 0) && (
                  <Text style={s.small}>
                    {bucket.expenses_cents > 0 ? `−${money(bucket.expenses_cents)}` : ''}
                    {bucket.expenses_cents > 0 && bucket.receipts_cents > 0 ? ' · ' : ''}
                    {bucket.receipts_cents > 0 ? `+${money(bucket.receipts_cents)} (доп.)` : ''}
                  </Text>
                )}
              </View>
              <Text style={s.fieldValue}>{money(bucket.closing_balance_cents)}</Text>
            </View>
          ))}
        </View>
      )}
      {data.trajectory?.length ? <Trajectory rows={data.trajectory} onOpen={onOpen} /> : null}
      {!calendarKnown && data.horizon && <Text style={s.small}>Для оценки всего периода добавьте даты и суммы будущих списаний.</Text>}
      {data.conditional && (
        <View style={s.conditional}>
          <Text style={s.cardTitle}>С учётом допущений</Text>
          <Amount label="Остаток к концу периода" cents={data.conditional.horizon_balance_cents} />
          <Amount label="Минимальный остаток" cents={data.conditional.minimum_balance_cents} />
          <Field
            label="Первая нехватка средств"
            value={data.conditional.first_zero_shortfall_date ? day(data.conditional.first_zero_shortfall_date) : undefined}
          />
          <Field
            label="Первое нарушение резерва"
            value={data.conditional.first_reserve_shortfall_date ? day(data.conditional.first_reserve_shortfall_date) : undefined}
          />
          <Amount label="Нехватка до нуля" cents={data.conditional.zero_shortfall_cents || undefined} />
          <Amount label="Нехватка до резерва" cents={data.conditional.reserve_shortfall_cents || undefined} />
          <Trajectory rows={data.conditional.trajectory} onOpen={onOpen} />
        </View>
      )}
      {!!data.recurring_estimates?.length && (
        <View style={s.conditional}>
          <Text style={s.cardTitle}>Оценка регулярных списаний</Text>
          <Text style={s.small}>
            {data.recurring_status === 'included'
              ? 'Эти списания учтены в условном прогнозе.'
              : 'Подтвердите допущение, чтобы учесть эти списания в условном прогнозе.'}
          </Text>
          {data.recurring_estimates.map((estimate, i) => (
            <View key={i} style={s.event}>
              <Field label={estimate.recipient_name ?? 'Получатель не указан'} value={`${day(estimate.date)} · ${money(estimate.amount_cents)}`} />
              {estimate.source_documents.map((tx) => (
                <Source key={tx.document_id} id={tx.document_id} onOpen={onOpen}
                  label={`Платёж за ${day(tx.execution_date)} · № ${tx.document_id}`} />
              ))}
            </View>
          ))}
        </View>
      )}
      {data.comparison && (
        <>
          <Text style={s.cardTitle}>Сравнение дат оплаты · {money(data.comparison.amount_cents)}</Text>
          <ComparisonProjection label="Сегодня" data={data.comparison.today} />
          <ComparisonProjection label={`Позже · ${day(data.comparison.date)}`} data={data.comparison.later} />
          {data.comparison.conditional_today && data.comparison.conditional_later && (
            <>
              <Text style={s.cardTitle}>С учётом допущений</Text>
              <ComparisonProjection label="Сегодня" data={data.comparison.conditional_today} />
              <ComparisonProjection label={`Позже · ${day(data.comparison.date)}`} data={data.comparison.conditional_later} />
            </>
          )}
        </>
      )}
    </Card>
  );
}

function ConflictCard({ data, onOpen }: { data: ChatData; onOpen: OpenDocument }) {
  return (
    <Card tone="warning">
      <View style={s.inline}>
        <Ionicons name="alert-circle-outline" size={22} color={colors.amber} accessible={false} />
        <Text style={[s.cardTitle, s.flex]}>Повтор остановлен</Text>
      </View>
      <Field label={`Счёт в истории · документ № ${data.source_document_id}`} value={data.historical_account} />
      {data.directory?.map((record) => (
        <Field key={record.recipient_id} label={`Счёт в справочнике · запись № ${record.recipient_id}`} value={record.account} />
      ))}
      {!data.directory?.length && <Text style={s.small}>В справочнике нет подходящих записей.</Text>}
      {data.bic_comparison === 'different' && <Text style={s.small}>БИК также различается.</Text>}
      <Source id={data.source_document_id} onOpen={onOpen} />
    </Card>
  );
}

const operations: Record<string, string> = {
  profile: 'Профиль клиента', documents: 'Исполненные документы', counterparties: 'Справочник получателей',
  balance: 'Доступный остаток', create: 'POST · создание', patch: 'PATCH · заполнение',
  sign: 'POST · подпись', settle: 'Исполнение',
};
const eventNames: Record<string, string> = {
  'bank.call': 'Запрос к банку', 'bank.result': 'Ответ банка', 'history.selected': 'Выбран документ из истории',
  'history.empty': 'В истории нет совпадений', 'history.incomplete': 'В документе не хватает реквизитов',
  'recipient.conflict': 'Расхождение при сверке реквизитов', 'recipient.verified': 'УНП, счёт и БИК совпали',
  'balance.read': 'Получен доступный остаток', 'payment.calculated': 'Рассчитан остаток после платежа',
  'forecast.calculated': 'Рассчитан прогноз', 'preview.ready': 'Подготовлена карточка',
  'signature.requested': 'Запрошен учебный код', 'confirm.recorded': 'Подтверждение сохранено',
  'confirm.invalid_code': 'Учебный код отклонён', 'confirm.chat_denied': 'В чате запрошено подписание',
  'confirm.rejected': 'Подтверждение отклонено', 'sign.accepted': 'Принят банком',
  'sign.awaiting_second_signature': 'Ожидает вторую подпись',
  'payment.executed': 'Исполнен в симуляции', 'payment.declined': 'Отклонён банком', 'draft.cancelled': 'Карточка отменена',
  'input.invalid': 'Ввод требует исправления', 'intent.unknown': 'Запрос требует уточнения',
  'intent.model_unavailable': 'Локальная модель недоступна',
  'intent.local_model': 'Намерение распознано локальной моделью', 'clarification.invalid_choice': 'Вариант недоступен',
  'payment.missing_fields': 'Не заполнены обязательные поля', 'account.unavailable': 'Счёт недоступен',
  'payment.structure_invalid': 'Поручение не прошло проверку структуры',
  'payment.duplicate_warning': 'Показано предупреждение о возможном дубле',
  'payment.duplicate_acknowledged': 'Пользователь решил продолжить после предупреждения',
  'forecast.plan_added': 'Добавлены события в план',
  'forecast.plan_updated': 'Событие плана изменено',
  'forecast.plan_removed': 'Событие плана удалено',
  'forecast.plan_cleared': 'План очищен',
  'forecast.prepare': 'Данные прогноза перепроверены для черновика',
  'context.reasoning_chain': 'Цепочка рассуждений по контексту диалога',
  'chat.read.completed': 'Выборка данных выполнена',
  'chat.read.rejected': 'Запрос к данным отклонён',
  'chat.read.source': 'Исходный документ',
  'payment.ineligible_request': 'Команда требует уточнения', 'payment.unsupported_parameters': 'Неподдерживаемые параметры платежа',
};

function ReasoningChainCard({ chain }: { chain: ReasoningChain }) {
  const windowLabel = chain.context_window_tokens >= 1024
    ? `${Math.round(chain.context_window_tokens / 1024)}K токенов`
    : `${chain.context_window_tokens} токенов`;
  return (
    <Card tone="accent">
      <View style={s.inline}>
        <View style={s.cardIcon}><Ionicons name="link-outline" size={19} color={colors.teal} accessible={false} /></View>
        <View style={s.flex}>
          <Text style={s.cardTitle}>Цепь рассуждений</Text>
          <Text style={s.small}>
            Окно {windowLabel} · {chain.history_turns_count} сообщ. в памяти
          </Text>
        </View>
      </View>
      {!!chain.referenced_summaries?.length && (
        <View style={s.conditional}>
          <Text style={s.fieldValue}>Опора на ранние сообщения</Text>
          {chain.referenced_summaries.map((item) => (
            <Field key={item.turn_number} label={`Сообщение №${item.turn_number}`} value={item.summary} />
          ))}
        </View>
      )}
      {!!chain.changes?.length && (
        <View style={s.conditional}>
          <Text style={s.fieldValue}>Применённые изменения</Text>
          {chain.changes.map((change, index) => (
            <Text key={index} style={s.small}>• {change}</Text>
          ))}
        </View>
      )}
      {!!chain.steps?.length && (
        <View style={s.timeline}>
          {chain.steps.map((step, index) => (
            <View key={index} style={s.timelineRow}>
              <View style={s.timelineDot} />
              <Text style={[s.small, s.flex]}>{step}</Text>
            </View>
          ))}
        </View>
      )}
    </Card>
  );
}

function AuditRow({ entry, onOpen }: { entry: AuditEntry; onOpen: OpenDocument }) {
  const status = entry.http_status ?? entry.status;
  const doc = entry.document_id ?? entry.source_document_id;
  const futurePayment = entry.payment_day && entry.payment_day !== entry.today ? entry.payment_day : undefined;
  return (
    <View style={s.auditRow}>
      <Text style={s.fieldValue}>{entry.event ? (eventNames[entry.event] ?? entry.event) : 'Ошибка запроса'}</Text>
      <Text style={s.small}>
        {[
          entry.operation && (operations[entry.operation] ?? entry.operation),
          entry.at && time(entry.at),
          entry.version && `Версия ${entry.version}`,
          status && `HTTP ${status}`,
          entry.bank_status && `Статус ${entry.bank_status}`,
          doc && `Документ № ${doc}`,
          entry.code,
        ].filter(Boolean).join(' · ')}
      </Text>
      <Field label="Счёт" value={entry.account} />
      <Field label="Исполнен" value={entry.execution_date ? day(entry.execution_date) : undefined} />
      <Field label="Баланс получен" value={entry.observed_at ? momentFormat.format(new Date(entry.observed_at)) : undefined} />
      <Field label="Счёт в истории" value={entry.historical_account} />
      {entry.directory?.map((record) => <Field key={record.recipient_id} label={`Справочник · № ${record.recipient_id}`} value={record.account} />)}
      {!!entry.referenced_turns?.length && (
        <Field label="Связанные сообщения" value={entry.referenced_turns.map((turn) => `№${turn}`).join(', ')} />
      )}
      {entry.changes?.map((change, index) => <Text key={index} style={s.small}>• {change}</Text>)}
      {entry.steps?.map((step, index) => <Text key={index} style={s.small}>{step}</Text>)}
      {futurePayment ? (
        <Amount label={`Остаток после расхода · ${day(futurePayment)}`} cents={entry.after_cents} />
      ) : entry.after_cents !== undefined && entry.balance_cents !== undefined && entry.amount_cents !== undefined ? (
        <Text style={s.small}>{money(entry.balance_cents)} − {money(entry.amount_cents)} = {money(entry.after_cents)}</Text>
      ) : (
        <Amount label={entry.event === 'history.selected' ? 'Сумма документа' : 'Доступно'} cents={entry.balance_cents ?? entry.amount_cents} />
      )}
      <Amount label="Заданный резерв" cents={entry.reserve_cents} />
      {entry.event === 'forecast.calculated' && (
        <>
          {entry.horizon && entry.calendar_status === 'unavailable' && (
            <Text style={s.small}>План на запрошенный период недоступен. Остаток к этой дате неизвестен.</Text>
          )}
          {entry.calendar_status === 'available' && (
            <>
              <Amount label="По известным списаниям" cents={entry.base_horizon_balance_cents ?? entry.horizon_balance_cents} />
              {!!entry.trajectory?.length && <Trajectory rows={entry.trajectory} onOpen={onOpen} />}
            </>
          )}
          {entry.conditional && (
            <>
              <Amount label="Остаток с учётом допущений" cents={entry.conditional.horizon_balance_cents} />
              <Trajectory rows={entry.conditional.trajectory} onOpen={onOpen} />
            </>
          )}
        </>
      )}
      {['history.selected', 'chat.read.source'].includes(entry.event ?? '') && <Source id={doc} onOpen={onOpen} />}
    </View>
  );
}

function Audit({ data, onOpen }: { data: Explanation; onOpen: OpenDocument }) {
  const facts = data.facts.filter((fact) =>
    fact.event !== 'bank.call' && (fact.event !== 'bank.result' || (fact.http_status ?? 200) >= 400));
  return (
    <Card>
      <Text style={s.cardTitle}>Как получен результат</Text>
      {data.summary && !data.payment_status && <Text style={s.body}>{data.summary}</Text>}
      {data.payment_status && (
        <>
          <Text style={s.body}>{data.payment_status.message}</Text>
          <Source id={data.payment_status.document_id} onOpen={onOpen} />
        </>
      )}
      {facts.map((entry, i) => <AuditRow key={i} entry={entry} onOpen={onOpen} />)}
      {data.events.length > 0 && (
        <>
          <Text style={s.cardTitle}>Журнал действий</Text>
          {data.events.map((entry, i) => <AuditRow key={i} entry={entry} onOpen={onOpen} />)}
        </>
      )}
      <Field label="ID запроса" value={data.trace_id} />
    </Card>
  );
}

function TraceDetails({
  id, onOpen, stage,
}: {
  id: string;
  onOpen: OpenDocument;
  stage?: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const [data, setData] = useState<Explanation>();
  const [error, setError] = useState('');
  useEffect(() => {
    if (!expanded) return;
    let current = true;
    demoRequest<Explanation>(`/api/traces/${id}`).then(
      (trace) => { if (current) { setData(trace); setError(''); } },
      (failure: unknown) => { if (current) setError(errorMessage(failure)); },
    );
    return () => { current = false; };
  }, [expanded, id, stage]);
  return (
    <View style={s.details}>
      <Action
        label={expanded ? 'Свернуть объяснение' : 'Почему? · Журнал'}
        icon={expanded ? 'chevron-up' : 'chevron-down'}
        onPress={() => { setError(''); setExpanded(!expanded); }}
        expanded={expanded}
      />
      {expanded && (error ? <Text style={s.errorText} accessibilityRole="alert">{error}</Text>
        : data ? <Audit data={data} onOpen={onOpen} />
        : <ActivityIndicator color={C.primary} accessibilityLabel="Загрузка объяснения" />)}
    </View>
  );
}

const stages: Record<string, { heading: string; detail: string; source?: string }> = {
  awaiting_confirmation: { heading: 'Ожидает подтверждения', detail: 'Проверьте реквизиты и запросите учебный SMS-код.' },
  awaiting_code: { heading: 'Ожидает учебный код', detail: 'Код подтверждает эту версию карточки.' },
  confirmed: { heading: 'Подтверждён', detail: 'Можно продолжить отправку по этой карточке.' },
  created: { heading: 'Поручение создано', detail: 'Можно продолжить заполнение этого поручения.' },
  filled: { heading: 'Поручение заполнено', detail: 'Можно продолжить подписание этого поручения.' },
  awaiting_second_signature: {
    heading: 'Ожидает вторую подпись',
    detail: 'Для отправки нужна ещё одна подпись.',
    source: 'Ответ банка при подписании',
  },
  accepted: {
    heading: 'Принят банком',
    detail: 'Исполнение ещё не подтверждено. Зачисление получателю неизвестно.',
    source: 'Ответ банка при подписании',
  },
  executed: {
    heading: 'Исполнен в симуляции',
    detail: 'Платёж исполнен на стороне плательщика. Зачисление получателю неизвестно.',
    source: 'Статус поручения в банке плательщика',
  },
  declined: {
    heading: 'Отклонён банком',
    detail: 'Откройте поручение и проверьте реквизиты.',
    source: 'Статус поручения в банке плательщика',
  },
  cancelled: { heading: 'Отменён', detail: 'Локальная карточка закрыта.' },
  stale: { heading: 'Карточку нужно обновить', detail: 'Повторите запрос для новой проверки остатка и реквизитов.' },
  expired: { heading: 'Срок карточки истёк', detail: 'Начните новый запрос, чтобы подготовить новую карточку.' },
};

function PaymentRoute() {
  return (
    <View style={s.timeline}>
      <Text style={s.fieldValue}>Путь межбанковского платежа</Text>
      <Field label="СДБО · система дистанционного обслуживания" value="Поручение подписано и принято банком · 17020" />
      <Field label="АБС банка плательщика" value="Банковская система обрабатывает поручение. Здесь возможны проверки комплаенса и ручной разбор." />
      <Field label="BISS · межбанковские расчёты" value="Между банками проходит расчёт. Симуляция показывает общий статус у плательщика." />
      <Field label="Банк получателя" value="Данные о зачислении недоступны. Получатель может проверить свою выписку." />
    </View>
  );
}

function DraftCard({
  draft, visible, onOpen, onStage, onStatusQuestion, sending,
}: {
  draft: Draft;
  visible: boolean;
  onOpen: OpenDocument;
  onStage: (draft: Draft) => void;
  onStatusQuestion: (draft: Draft) => void;
  sending: boolean;
}) {
  const [challenge, setChallenge] = useState<Challenge>();
  const [code, setCode] = useState('');
  const [pending, setPending] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [error, setError] = useState('');
  const busy = useRef(false);
  const revision = useRef(0);
  const stageCallback = useRef(onStage);
  stageCallback.current = onStage;

  useEffect(() => {
    if (draft.stage !== 'awaiting_code') {
      setChallenge(undefined);
      setCode('');
    }
    if (draft.stage === 'cancelled') {
      setUncertain(false);
      setError('');
    }
  }, [draft.stage]);

  useEffect(() => {
    if (!visible || !['awaiting_confirmation', 'awaiting_code', 'accepted'].includes(draft.stage)) return;
    let current = true;
    let reading = false;
    async function readStatus() {
      if (busy.current || reading) return;
      reading = true;
      const started = revision.current;
      try {
        const next = await demoRequest<Draft>(draftPath(draft));
        if (!current || revision.current !== started) return;
        if (next.stage !== draft.stage || next.actions.join() !== draft.actions.join()) {
          stageCallback.current(next);
          setError('');
        }
        setUncertain(false);
        if (draft.stage === 'accepted') setError('');
      } catch (failure) {
        if (current && revision.current === started && draft.stage === 'accepted') {
          setError(`${errorMessage(failure)} Проверьте эту же карточку позже.`);
        }
      } finally {
        reading = false;
      }
    }
    void readStatus();
    const id = setInterval(() => void readStatus(), draft.stage === 'accepted' ? 1000 : 5000);
    return () => { current = false; clearInterval(id); };
  }, [visible, draft]);

  async function act(action: 'signature-challenge' | 'confirm' | 'cancel' | 'refresh', acknowledgedDocumentId?: number) {
    if (busy.current || sending) return;
    busy.current = true;
    revision.current += 1;
    setPending(true);
    setError('');
    const path = draftPath(draft);
    const version = { version: draft.version };
    try {
      if (action === 'signature-challenge') {
        const result = await demoRequest<Challenge | { duplicate: Duplicate }>(`${path}/${action}`, {
          ...version, acknowledged_document_id: acknowledgedDocumentId,
        });
        if ('duplicate' in result) {
          stageCallback.current({ ...draft, duplicate: result.duplicate });
        } else {
          setChallenge(result);
          stageCallback.current({ ...draft, duplicate: undefined, stage: 'awaiting_code', actions: ['confirm', 'cancel'] });
        }
      } else {
        const body = action === 'confirm' && draft.actions.includes('confirm') ? { ...version, code } : version;
        const next = await demoRequest<Draft>(action === 'refresh' ? path : `${path}/${action}`, action === 'refresh' ? undefined : body);
        stageCallback.current(next);
      }
      setUncertain(false);
    } catch (failure) {
      setError(errorMessage(failure));
      if (action !== 'refresh') {
        try {
          stageCallback.current(await demoRequest<Draft>(path));
          setUncertain(false);
        } catch {
          setUncertain(true);
        }
      }
    } finally {
      if (action === 'confirm') setCode('');
      busy.current = false;
      setPending(false);
    }
  }

  const payment = draft.payment;
  const status = stages[draft.stage] ?? { heading: draft.stage, detail: '' };
  const draftOpen = isOpenDraft(draft);
  const declined = draft.stage === 'declined';
  const duplicate = draft.duplicate;
  const duplicateDate = duplicate?.status_date ?? duplicate?.document_date;
  return (
    <>
      <Card>
        <View style={s.inline}>
          <View style={s.cardIcon}><Ionicons name="receipt-outline" color={colors.teal} size={19} accessible={false} /></View>
          <View style={s.flex}>
            <Text style={s.small}>Карточка платежа · версия {draft.version}</Text>
            <Text style={s.cardTitle}>{payment.recipient_name}</Text>
          </View>
        </View>
        <Text style={s.bigAmount}>{money(payment.amount_cents)}</Text>
        <View style={[s.statusBox, declined && s.declineBox]}>
          <Text style={[s.statusTitle, declined && s.errorText]} accessibilityLiveRegion="polite">
            {status.heading}{draft.bank_status ? ` · ${draft.bank_status}` : ''}
          </Text>
          {declined && (
            <>
              <Field label="Причина отказа" value={draft.business_description ?? 'Банк не указал причину.'} />
              <Text style={s.small}>Резерв снят, списания по поручению не было.</Text>
            </>
          )}
          <Text style={s.small}>
            {declined ? draft.payment_status?.next_step ?? status.detail : draft.payment_status?.message ?? status.detail}
          </Text>
          <Field label="Источник статуса" value={declined || !draft.payment_status ? status.source : undefined} />
          {draftOpen && <Text style={s.small}>Действует до {time(draft.expires_at)}</Text>}
        </View>
        <Field label="Назначение платежа" value={payment.purpose} />
        <View style={s.requisites}>
          <Field label="Плательщик" value={payment.payer_name} />
          <Field label="УНП плательщика" value={payment.payer_unp} />
          <Field label="Счёт списания" value={payment.account} />
          <Field label="УНП получателя" value={payment.recipient_unp} />
          <Field label="Счёт получателя" value={payment.recipient_account} />
          <Field label="БИК банка получателя" value={payment.recipient_bic} />
          <Field label="Банк получателя" value={payment.recipient_bank_name} />
        </View>
        <View style={s.requisites}>
          <Amount label="Доступно до платежа" cents={payment.balance_cents} />
          <Amount label="Расчётный остаток при исполнении" cents={payment.balance_cents - payment.amount_cents} />
          <Amount label="Заданный резерв" cents={payment.reserve_cents} />
        </View>
        <Source id={payment.source_document_id} onOpen={onOpen} label="Открыть исходный платёж" />
        {['accepted', 'executed', 'declined'].includes(draft.stage) && <PaymentRoute />}
        {draft.document_id != null && <Field label="Банковский документ" value={`№ ${draft.document_id}`} />}
        {draft.document_id != null && ['awaiting_second_signature', 'accepted', 'executed', 'declined'].includes(draft.stage) && (
          <Source id={draft.document_id} onOpen={onOpen} label="Открыть новое поручение в документах" />
        )}
        {['accepted', 'executed', 'declined'].includes(draft.stage) && (
          <Action label={declined ? paymentStatusPrompt : creditStatusPrompt} icon="help-circle-outline"
            onPress={() => onStatusQuestion(draft)} disabled={sending} />
        )}
        {error ? <Text style={s.errorText} accessibilityRole="alert">{error}</Text> : null}
        {pending && <ActivityIndicator color={C.primary} accessibilityLabel="Обработка операции" />}
        {(uncertain || (error && draft.stage === 'accepted')) && (
          <Action label="Проверить состояние" onPress={() => void act('refresh')} disabled={pending || sending} icon="refresh-outline" />
        )}
        {draft.actions.includes('request_signature') && !uncertain && (
          duplicate ? (
            <Card tone="warning">
              <Text style={s.cardTitle} accessibilityRole="alert">Возможный дубль платежа</Text>
              <Text style={s.body}>Сверьте существующее поручение перед повторной оплатой.</Text>
              <Field label={`Поручение № ${duplicate.document_id}`} value={duplicate.status_name} />
              <Field label={duplicate.status_date ? 'Дата статуса' : 'Дата документа'} value={duplicateDate ? day(duplicateDate) : undefined} />
              <Source id={duplicate.document_id} onOpen={onOpen} label="Открыть возможный дубль в документах" />
              <Action label="Всё равно запросить учебный код" icon="shield-checkmark-outline" variant="outline"
                onPress={() => void act('signature-challenge', duplicate.document_id)} disabled={pending || sending} />
            </Card>
          ) : (
            <Action label="Запросить учебный SMS-код" icon="shield-checkmark-outline" variant="primary"
              onPress={() => void act('signature-challenge')} disabled={pending || sending} />
          )
        )}
        {draft.actions.includes('confirm') && !uncertain && (
          <View style={s.challenge}>
            {challenge ? (
              <>
                <Text style={s.small}>Учебное SMS · действует до {time(challenge.expires_at)}</Text>
                <Text style={s.challengeCode} selectable accessibilityLabel={`Учебный код ${challenge.code.split('').join(' ')}`}>{challenge.code}</Text>
              </>
            ) : <Text style={s.small}>Введите выданный код. После окончания его срока можно запросить новый.</Text>}
            <TextInput
              accessibilityLabel="Учебный SMS-код"
              value={code}
              onChangeText={(value) => setCode(value.replace(/[^0-9]/g, '').slice(0, 4))}
              style={s.codeInput}
              placeholder="4 цифры"
              placeholderTextColor={colors.muted}
              inputMode="numeric"
              autoComplete="off"
              textContentType="none"
              autoCorrect={false}
              editable={!pending && !sending}
              maxLength={4}
              secureTextEntry
            />
            <Action label="Подтвердить и отправить" variant="primary" icon="checkmark"
              onPress={() => void act('confirm')} disabled={pending || sending || code.length !== 4}
            />
          </View>
        )}
        {draft.actions.includes('resume_confirmation') && !uncertain && (
          <Action label="Продолжить отправку" icon="refresh-outline" variant="primary" onPress={() => void act('confirm')} disabled={pending || sending} />
        )}
        {draft.actions.includes('cancel') && !uncertain && (
          <Action label="Отменить карточку" onPress={() => void act('cancel')} disabled={pending || sending} />
        )}
      </Card>
      <TraceDetails id={draft.trace_id} onOpen={onOpen} stage={duplicate ? `${draft.stage}:${duplicate.document_id}` : draft.stage} />
    </>
  );
}

function Reply({
  reply, active, updatedDraft, visible, onOpen, onStage, onStatusQuestion, onChoose, busy, onRetry, onForecastAction,
}: {
  reply: Response;
  active: boolean;
  updatedDraft?: Draft;
  visible: boolean;
  busy: boolean;
  onOpen: OpenDocument;
  onStage: (draft: Draft) => void;
  onStatusQuestion: (draft: Draft) => void;
  onChoose: (choice: Choice) => void;
  onRetry: () => void;
  onForecastAction?: (operation: ForecastAction, label: string) => void;
}) {
  const { data } = reply;
  return (
    <View style={s.assistant}>
      <Text style={s.actor}>Ассистент</Text>
      <View style={s.bubble}><Text style={s.body} accessibilityLiveRegion="polite">{reply.message}</Text></View>
      {reply.state === 'assistant_answer' && reply.actions.map(({ type, document_id }) => (
        type === 'open_document' && document_id != null
          ? <Source key={document_id} id={document_id} onOpen={onOpen} label={`Открыть документ № ${document_id}`} />
          : null
      ))}
      {data.reasoning_chain && <ReasoningChainCard chain={data.reasoning_chain} />}
      {reply.state === 'balance' && (
        <Card tone="accent">
          <Text style={s.cardTitle}>Доступный остаток</Text>
          {data.balance_cents !== undefined && <Text style={s.bigAmount}>{money(data.balance_cents)}</Text>}
          <Field label="Расчётный счёт" value={data.account} />
          <Field label="Получен из банка" value={data.observed_at ? momentFormat.format(new Date(data.observed_at)) : undefined} />
        </Card>
      )}
      {reply.state === 'forecast' && <ForecastCard data={data} onOpen={onOpen} />}
      {reply.state === 'forecast' && onForecastAction && (
        <ForecastControls data={data} busy={busy} onAction={onForecastAction} />
      )}
      {reply.state === 'recipient_conflict' && <ConflictCard data={data} onOpen={onOpen} />}
      {reply.state === 'counterparty_check' && data.recipient && (
        <Card tone="accent">
          <Text style={s.cardTitle}>{data.recipient.name}</Text>
          <Field label="УНП" value={data.recipient.unp} />
          <Field label="Счёт получателя" value={data.recipient.account} />
          <Field label="БИК" value={data.recipient.bic} />
          <Field label="Банк" value={data.recipient.bank} />
          <Field label="Источник" value="Справочник получателей этой организации" />
        </Card>
      )}
      {reply.state === 'insufficient_funds' && (
        <Card tone="warning">
          <Text style={s.cardTitle}>Платёж нарушит заданный резерв</Text>
          <CalculationFields data={data} />
        </Card>
      )}
      {data.transactions?.map((tx) => (
        <Card key={tx.document_id}>
          <Text style={s.small}>Исполненный платёж · № {tx.document_id}</Text>
          <Text style={s.cardTitle}>{tx.recipient_name ?? 'Получатель неизвестен'}</Text>
          {tx.amount_cents != null && <Text style={s.bigAmount}>{money(tx.amount_cents)}</Text>}
          <Field label="Дата исполнения" value={tx.execution_date ? day(tx.execution_date) : 'Не указана'} />
          <Field label="Назначение" value={tx.purpose} />
          <Source id={tx.document_id} onOpen={onOpen} />
        </Card>
      ))}
      {reply.state === 'incomplete_payment' && <Source id={data.source_document_id} onOpen={onOpen} />}
      {reply.state === 'invalid_payment' && <Source id={reply.actions.find((action) => action.type === 'open_document')?.document_id} onOpen={onOpen} />}
      {['payment_status', 'explanation'].includes(reply.state) && <Source id={data.payment_status?.document_id} onOpen={onOpen} />}
      {reply.state === 'explanation' && data.trace_id && data.facts && data.events && (
        <Audit data={{ trace_id: data.trace_id, facts: data.facts, events: data.events }} onOpen={onOpen} />
      )}
      {active && data.options?.map((choice) => (
        <Action key={choice.id} label={choice.label} icon="chevron-forward" variant="outline"
          onPress={() => onChoose(choice)} disabled={busy}
        />
      ))}
      {active && reply.state === 'bank_error' && !data.options?.length && (
        <Action label="Повторить запрос" icon="refresh-outline" onPress={onRetry} disabled={busy} />
      )}
      {data.draft && reply.state !== 'cancelled' ? (
        <DraftCard key={data.draft.id} draft={updatedDraft ?? data.draft} visible={visible} sending={busy}
          onOpen={onOpen} onStage={onStage} onStatusQuestion={onStatusQuestion}
        />
      ) : reply.trace_id && reply.state !== 'explanation' ? <TraceDetails id={reply.trace_id} onOpen={onOpen} /> : null}
    </View>
  );
}

const balancePrompt = 'Сколько сейчас на счёте?';
const forecastPrompt = 'Хватит ли до конца месяца, если сегодня заплачу 850? Оставь 500';
const paymentStatusPrompt = 'Какой статус платежа?';
const creditStatusPrompt = 'Деньги уже у получателя?';
const recipientCheckPrompt = 'Проверь контрагента по УНП';

const paymentTerms = [
  ['17020 · Принят банком', 'Банк плательщика принял подписанное поручение в обработку.'],
  ['17041 · Исполнен', 'Исполнение подтверждено на стороне плательщика. Зачисление проверяет банк получателя.'],
  ['УНП', 'Учётный номер плательщика. Помогает однозначно определить организацию или ИП.'],
  ['БИК', 'Банковский идентификационный код. Используется, чтобы определить банк получателя.'],
  ['Резерв', 'В прогнозе это сумма, которую вы хотите оставить на счёте. Банк отдельно резервирует средства по принятым поручениям.'],
  ['Операционный день', 'Период, в который банк проводит операции текущей датой. Время приёма зависит от банка и вида платежа.'],
];

type Starter = {
  title: string;
  subtitle: string;
  icon: keyof typeof Ionicons.glyphMap;
  command: ChatCommand;
};

const starters: Starter[] = [
  {
    title: 'Повторить платёж',
    subtitle: 'Сверить реквизиты и подготовить 850 BYN',
    icon: 'repeat-outline',
    command: { sample: 20095193, label: 'Повторить платёж', intent: 'repeat' },
  },
  {
    title: 'Проверить реквизиты',
    subtitle: 'Посмотреть пример с расхождением счетов',
    icon: 'shield-checkmark-outline',
    command: { sample: 20095197, label: 'Проверить реквизиты', intent: 'conflict' },
  },
  {
    title: 'Найти платёж',
    subtitle: 'Открыть исходное поручение',
    icon: 'search-outline',
    command: { sample: 20095193, label: 'Найти платёж', intent: 'find' },
  },
  {
    title: 'Узнать остаток',
    subtitle: 'Проверить доступные средства',
    icon: 'wallet-outline',
    command: { message: balancePrompt },
  },
  {
    title: 'Хватит ли после оплаты?',
    subtitle: 'Сравнить даты и подготовить платёж',
    icon: 'analytics-outline',
    command: { message: forecastPrompt },
  },
  {
    title: 'Проверить контрагента',
    subtitle: 'Сверить УНП и реквизиты в справочнике',
    icon: 'business-outline',
    command: { message: recipientCheckPrompt },
  },
];

async function submitCommand(command: ChatCommand, clientId: number) {
  if ('forecast' in command) {
    const reply = await demoRequest<Response>('/api/chat/forecast-action', { ...command.trace, ...command.forecast });
    return { label: command.label, reply };
  }
  if ('choice' in command) {
    const reply = await demoRequest<Response>('/api/chat/choices', { ...command.trace, choice: command.choice.id });
    return { label: command.choice.label, reply };
  }
  if ('sample' in command) {
    const sample = await getDemoDocument(command.sample);
    const recipient = sample.recipient_unp || sample.recipient_name;
    if (!recipient) throw new Error('В примере не указан получатель. Введите запрос вручную.');
    const display = sample.recipient_name || recipient;
    const message = command.intent === 'find'
      ? `Найди платёж ${recipient}${sample.execution_date ? ` от ${sample.execution_date.slice(0, 10)}` : ''}`
      : `Повтори последний платёж ${recipient}${command.intent === 'repeat' ? ', но на 850 BYN. Оставь 500' : ''}`;
    const reply = await demoRequest<Response>('/api/chat', { message, client_id: clientId });
    return { label: message.replace(recipient, display), reply };
  }
  const reply = await demoRequest<Response>('/api/chat', {
    message: command.message,
    ...command.trace,
    client_id: clientId,
    draft_id: command.draft?.id,
    draft_version: command.draft?.version,
  });
  return { label: command.label ?? command.message, reply };
}

function PaymentChatSession({ visible, onClose, onOpenDocument, clientId, recipientCheckRequest }: ChatProps) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [restored, setRestored] = useState<Draft[]>([]);
  const [draftUpdates, setDraftUpdates] = useState<Record<string, Draft>>({});
  const [restoreError, setRestoreError] = useState('');
  const [restoreAttempt, setRestoreAttempt] = useState(0);
  const [input, setInput] = useState('');
  const [awaiting, setAwaiting] = useState<Trace>();
  const [pending, setPending] = useState<{ label: string; usesModel: boolean }>();
  const pendingLabel = pending?.label ?? '';
  const [failure, setFailure] = useState<{ message: string; command?: ChatCommand }>();
  const [lastCommand, setLastCommand] = useState<ChatCommand>();
  const [termsExpanded, setTermsExpanded] = useState(false);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [voiceError, setVoiceError] = useState('');
  const audioRecorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const recorderState = useAudioRecorderState(audioRecorder);
  const handledRecipientCheck = useRef(0);
  const busy = useRef(false);
  const voiceLock = useRef(false);
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const shouldScroll = useRef(false);
  const composer = useRef<ComponentRef<typeof TextInput>>(null);
  const insets = useSafeAreaInsets();

  useEffect(() => {
    if (!visible) return;
    let current = true;
    demoRequest<{ drafts: Draft[] }>('/api/drafts').then(
      (data) => {
        if (!current) return;
        if (!busy.current && data.drafts.length > 0) shouldScroll.current = true;
        setRestored([...data.drafts].reverse());
        setRestoreError('');
      },
      (error: unknown) => {
        if (!current) return;
        if (!isSessionError(error)) setRestoreError(errorMessage(error));
      },
    );
    return () => { current = false; };
  }, [visible, restoreAttempt]);

  async function send(command: ChatCommand) {
    if (busy.current) return;
    busy.current = true;
    shouldScroll.current = true;
    setFailure(undefined);
    setPending({
      label: 'choice' in command ? command.choice.label : 'message' in command ? command.message : command.label,
      usesModel: 'message' in command || 'sample' in command,
    });
    try {
      const turn = await submitCommand(command, clientId);
      setTurns((previous) => [...previous, turn]);
      const { reply } = turn;
      if (reply.state === 'cancelled' && reply.data.draft) notifyStage(reply.data.draft);
      if (!['explanation', 'no_trace', 'confirmation_required', 'payment_status', 'cancelled'].includes(reply.state)) {
        setAwaiting(reply.can_continue && reply.trace_id && reply.version !== undefined
          ? { trace_id: reply.trace_id, version: reply.version } : undefined);
      }
      setLastCommand(reply.state === 'bank_error' && !reply.can_continue && 'message' in command
        ? { message: command.message } : command);
    } catch (error) {
      const lostContext = 'trace' in command && command.trace &&
        error instanceof DemoApiError && [401, 404, 409].includes(error.status);
      if (lostContext) {
        setAwaiting(undefined);
        if ('message' in command) setInput(command.message);
      }
      setFailure({ message: errorMessage(error), command: lostContext ? undefined : command });
    } finally {
      busy.current = false;
      setPending(undefined);
    }
  }

  useEffect(() => {
    if (!visible || pendingLabel || recipientCheckRequest === handledRecipientCheck.current) return;
    handledRecipientCheck.current = recipientCheckRequest;
    setInput('');
    void send({ message: recipientCheckPrompt });
  }, [visible, pendingLabel, recipientCheckRequest]);

  function sendInput() {
    const message = input.trim();
    if (!message || busy.current || recorderState.isRecording || voiceBusy) return;
    setVoiceError('');
    setInput('');
    const asksWhy = /^почему(?: ты так реши(?:л|ла))?[.!?]*$/i.test(message);
    void send({ message, trace: asksWhy ? undefined : awaiting, draft: activeDraft });
  }

  async function toggleVoiceInput() {
    if (voiceLock.current || busy.current) return;
    voiceLock.current = true;
    setVoiceError('');
    try {
      if (recorderState.isRecording) {
        setVoiceBusy(true);
        await audioRecorder.stop();
        const uri = audioRecorder.uri;
        if (!uri) {
          setVoiceError('Не удалось получить аудиозапись. Повторите попытку.');
          return;
        }
        const transcript = await transcribeSpeech(uri);
        const text = transcript.text.trim();
        if (!text) {
          setVoiceError('Речь не распознана. Повторите фразу ближе к микрофону.');
          return;
        }
        setInput((current) => (current.trim() ? `${current.trim()} ${text}` : text));
        composer.current?.focus();
      } else {
        const permission = await AudioModule.requestRecordingPermissionsAsync();
        if (!permission.granted) {
          setVoiceError('Нет доступа к микрофону. Разрешите доступ в настройках браузера или устройства.');
          return;
        }
        await setAudioModeAsync({ playsInSilentMode: true, allowsRecording: true });
        await audioRecorder.prepareToRecordAsync();
        audioRecorder.record();
      }
    } catch (error) {
      setVoiceError(errorMessage(error));
    } finally {
      setVoiceBusy(false);
      voiceLock.current = false;
    }
  }

  function openDocument(id: number) {
    onClose();
    onOpenDocument(id);
  }

  function notifyStage(draft: Draft) {
    if (draft.stage === 'accepted' || draft.stage === 'executed') shouldScroll.current = true;
    setDraftUpdates((current) => current[draft.id]?.stage === 'cancelled' && draft.stage !== 'cancelled'
      ? current
      : { ...current, [draft.id]: draft });
  }

  function askPaymentStatus(draft: Draft) {
    void send({
      message: draft.stage === 'declined' ? paymentStatusPrompt : creditStatusPrompt,
      trace: { trace_id: draft.trace_id, version: draft.version },
    });
  }

  const originalDrafts = turns
    .filter((turn) => turn.reply.state !== 'cancelled')
    .flatMap((turn) => turn.reply.data.draft ? [turn.reply.data.draft] : []);
  const originalDraftIds = new Set(originalDrafts.map((draft) => draft.id));
  const recovered = restored.filter((draft) => !originalDraftIds.has(draft.id));
  const activeDraft = [...recovered, ...originalDrafts].reverse()
    .map((draft) => draftUpdates[draft.id] ?? draft)
    .find(isOpenDraft);
  const suggested = clientId === primaryProfile ? starters : starters.filter((item) => !('sample' in item.command));
  const home = turns.length === 0 && !recovered.length && !pendingLabel;

  return (
    <Modal visible={visible} animationType="slide" onRequestClose={onClose}>
      <View style={s.root}>
        <KeyboardAvoidingView style={s.frame} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <View style={[s.header, { paddingTop: Platform.OS === 'android' ? 0 : insets.top }]}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Закрыть чат"
              onPress={onClose}
              style={({ pressed }) => [s.close, pressed && s.pressed]}
            >
              <Ionicons name="arrow-back" size={22} color={colors.ink} accessible={false} />
            </Pressable>
            <Text style={[s.flex, s.headerTitle]} accessibilityRole="header" numberOfLines={1} adjustsFontSizeToFit>
              Платёжный ассистент
            </Text>
          </View>
          <ScrollView
            ref={scroll}
            style={s.flex}
            contentContainerStyle={s.thread}
            keyboardShouldPersistTaps="handled"
            onContentSizeChange={() => {
              if (shouldScroll.current) {
                scroll.current?.scrollToEnd({ animated: false });
                shouldScroll.current = false;
              }
            }}
          >
            {home && (
              <View style={s.hero}>
                <Image source={Images.sberGradient} style={s.heroLogo} accessible={false} />
                <Text accessibilityRole="header" style={s.heroTitle}>Платёж с проверкой</Text>
                <Text style={s.heroCopy}>Найдите платёж, сверьте реквизиты или узнайте, сколько останется на счёте после оплаты.</Text>
              </View>
            )}
            {restoreError ? (
              <Card tone="warning">
                <Text style={s.errorText} accessibilityRole="alert">{restoreError}</Text>
                <Action label="Восстановить карточки" onPress={() => { setRestoreError(''); setRestoreAttempt((current) => current + 1); }} icon="refresh-outline" />
              </Card>
            ) : null}
            {recovered.length > 0 && <Text style={s.actor}>Карточки этой сессии</Text>}
            {recovered.map((draft) => (
              <View key={draft.id} style={s.assistant}>
                <DraftCard draft={draftUpdates[draft.id] ?? draft} visible={visible} sending={Boolean(pendingLabel)}
                  onOpen={openDocument} onStage={notifyStage} onStatusQuestion={askPaymentStatus}
                />
              </View>
            ))}
            {home && (
              <View style={s.starters}>
                {suggested.map((item) => (
                  <Pressable
                    key={item.title}
                    accessibilityRole="button"
                    disabled={Boolean(pendingLabel)}
                    accessibilityState={{ disabled: Boolean(pendingLabel) }}
                    style={({ pressed }) => [s.starter, pressed && s.pressed, Boolean(pendingLabel) && s.disabled]}
                    onPress={() => { void send(item.command); }}
                  >
                    <View style={s.starterIcon}><Ionicons name={item.icon} size={19} color={colors.teal} accessible={false} /></View>
                    <View style={s.flex}>
                      <Text style={s.starterTitle}>{item.title}</Text>
                      <Text style={s.small}>{item.subtitle}</Text>
                    </View>
                    <Ionicons name="chevron-forward" size={17} color={colors.muted} accessible={false} />
                  </Pressable>
                ))}
              </View>
            )}
            <Action label="Термины платежей" icon={termsExpanded ? 'chevron-up' : 'information-circle-outline'}
              onPress={() => setTermsExpanded((current) => !current)} expanded={termsExpanded} />
            {termsExpanded && (
              <Card>
                {paymentTerms.map(([term, definition]) => <Field key={term} label={term} value={definition} />)}
              </Card>
            )}
            {turns.map((turn, i) => {
              const activeChoice = turn.reply.trace_id === awaiting?.trace_id && turn.reply.version === awaiting?.version;
              const latest = i === turns.length - 1;
              const { trace_id, version } = turn.reply;
              const forecastTrace = latest && trace_id && version !== undefined ? { trace_id, version } : undefined;
              return (
                <View style={s.turn} key={i}>
                  <View style={s.user}>
                    <Text style={s.userActor}>Вы</Text>
                    <Text style={s.userText}>{turn.label}</Text>
                  </View>
                  <Reply reply={turn.reply} active={turn.reply.data.options?.length ? activeChoice : latest} visible={visible}
                    updatedDraft={turn.reply.data.draft ? draftUpdates[turn.reply.data.draft.id] : undefined}
                    busy={Boolean(pendingLabel)} onOpen={openDocument} onStage={notifyStage}
                    onStatusQuestion={askPaymentStatus}
                    onChoose={(choice) => { if (awaiting) void send({ choice, trace: awaiting }); }}
                    onRetry={() => { if (lastCommand) void send(lastCommand); }}
                    onForecastAction={forecastTrace
                      ? (forecast, label) => { void send({ forecast, label, trace: forecastTrace }); }
                      : undefined}
                  />
                </View>
              );
            })}
            {pendingLabel ? (
              <View style={s.turn}>
                <View style={s.user}>
                  <Text style={s.userActor}>Вы</Text>
                  <Text style={s.userText}>{pendingLabel}</Text>
                </View>
                <View style={s.loading} accessibilityLiveRegion="polite">
                  {pending?.usesModel && (
                    <View style={s.inline}>
                      <Ionicons name="link-outline" size={16} color={colors.teal} accessible={false} />
                      <Text style={s.small}>Цепь рассуждений</Text>
                    </View>
                  )}
                  <View style={s.inline}>
                    <ActivityIndicator size="small" color={C.primary} />
                    <Text style={s.small}>{pending?.usesModel ? 'Обрабатываю запрос…' : 'Проверяю данные…'}</Text>
                  </View>
                </View>
              </View>
            ) : null}
            {failure && (
              <Card tone="warning">
                <Text style={s.errorText} accessibilityRole="alert">{failure.message}</Text>
                {failure.command && <Action label="Повторить запрос" icon="refresh-outline" onPress={() => {
                  if (failure.command) void send(failure.command);
                }} />}
              </Card>
            )}
          </ScrollView>
          <View style={[s.composerArea, { paddingBottom: Math.max(insets.bottom, 14) }]}>
            {awaiting && (
              <View style={s.composerTools}>
                <Action label="Начать новый запрос" icon="add-outline" disabled={Boolean(pendingLabel)}
                  onPress={() => { setAwaiting(undefined); setInput(''); composer.current?.focus(); }}
                />
              </View>
            )}
            {activeDraft && <Text style={s.small}>Открытая карточка · {activeDraft.payment.recipient_name}</Text>}
            {recorderState.isRecording && (
              <Text style={s.voiceStatus} accessibilityLiveRegion="polite">
                Идёт запись голоса… Нажмите квадрат стоп по завершении
              </Text>
            )}
            {!recorderState.isRecording && voiceBusy && (
              <Text style={s.voiceStatus} accessibilityLiveRegion="polite">
                Распознаю речь через Whisper…
              </Text>
            )}
            {!!voiceError && <Text style={s.errorText} accessibilityRole="alert">{voiceError}</Text>}
            <View style={s.composer}>
              <TextInput
                ref={composer}
                style={s.input}
                accessibilityLabel="Сообщение ассистенту"
                placeholder={awaiting ? 'Ответьте на уточнение' : 'Напишите запрос'}
                placeholderTextColor={colors.muted}
                value={input}
                onChangeText={setInput}
                onSubmitEditing={sendInput}
                returnKeyType="send"
                submitBehavior="submit"
                maxLength={2000}
                autoComplete="off"
              />
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={recorderState.isRecording ? 'Остановить запись голоса' : 'Голосовой ввод'}
                accessibilityState={{ disabled: voiceBusy || Boolean(pendingLabel), busy: voiceBusy }}
                onPress={() => { void toggleVoiceInput(); }}
                disabled={voiceBusy || Boolean(pendingLabel)}
                style={({ pressed }) => [
                  s.voiceButton,
                  recorderState.isRecording && s.voiceButtonActive,
                  pressed && s.pressed,
                  (voiceBusy || Boolean(pendingLabel)) && s.disabled,
                ]}
              >
                {voiceBusy ? (
                  <ActivityIndicator size="small" color="#21a038" accessible={false} />
                ) : recorderState.isRecording ? (
                  <View style={s.stopSquare} accessible={false} />
                ) : (
                  <SvgIcons.SberMicIcon width={22} height={22} accessible={false} />
                )}
              </Pressable>
              <Pressable
                accessibilityRole="button" accessibilityLabel="Отправить сообщение"
                accessibilityState={{ disabled: !input.trim() || Boolean(pendingLabel) || recorderState.isRecording || voiceBusy }}
                onPress={sendInput} disabled={!input.trim() || Boolean(pendingLabel) || recorderState.isRecording || voiceBusy}
                style={({ pressed }) => [
                  s.send,
                  pressed && s.pressed,
                  (!input.trim() || pendingLabel || recorderState.isRecording || voiceBusy) && s.sendDisabled,
                ]}
              >
                <Ionicons name="arrow-up" size={23} color={C.white} accessible={false} />
              </Pressable>
            </View>
          </View>
        </KeyboardAvoidingView>
      </View>
    </Modal>
  );
}

export default function PaymentChat(props: ChatProps) {
  return <PaymentChatSession key={props.clientId} {...props} />;
}

const colors = {
  ink: '#182b34',
  teal: '#075e65',
  muted: '#4d616b',
  paper: '#f5f8fb',
  surface: '#ffffff',
  line: '#dce7ed',
  mint: '#e7f4f2',
  mintStrong: '#cde6e1',
  amber: '#85521d',
  amberPaper: '#fff8ed',
  amberLine: '#ecd7ba',
  danger: '#9e2740',
};

const s = StyleSheet.create({
  root: { flex: 1, alignItems: 'center', backgroundColor: C.outerWebBg },
  frame: {
    width: '100%', maxWidth: 650, flex: 1, backgroundColor: colors.paper,
    borderColor: colors.line, borderLeftWidth: Platform.OS === 'web' ? 1 : 0,
    borderRightWidth: Platform.OS === 'web' ? 1 : 0,
  },
  flex: { flex: 1, minWidth: 0 },
  header: {
    paddingBottom: 4, paddingHorizontal: 15, backgroundColor: colors.surface,
    borderBottomColor: colors.line, borderBottomWidth: 1, flexDirection: 'row', alignItems: 'center', gap: 10,
  },
  close: {
    width: 44, height: 44, borderRadius: 13, backgroundColor: colors.paper, alignItems: 'center', justifyContent: 'center',
  },
  headerTitle: { fontFamily: Fonts.displaySemiBold, fontSize: 19, lineHeight: 23, color: colors.ink },
  thread: { paddingHorizontal: 18, paddingTop: 8, paddingBottom: 24, gap: 17 },
  hero: { gap: 8 },
  heroLogo: { width: 36, height: 36 },
  heroTitle: { fontFamily: Fonts.displayBold, color: colors.ink, fontSize: 31, lineHeight: 35, letterSpacing: -0.5 },
  heroCopy: { fontFamily: Fonts.textRegular, color: colors.muted, fontSize: 14, lineHeight: 21, maxWidth: 400 },
  starters: { gap: 8 },
  starter: {
    backgroundColor: colors.surface, borderRadius: 13, borderColor: colors.line, borderWidth: 1, minHeight: 61,
    padding: 10, flexDirection: 'row', alignItems: 'center', gap: 10,
  },
  starterIcon: {
    width: 35, height: 35, borderRadius: 10, backgroundColor: colors.mint, alignItems: 'center', justifyContent: 'center',
  },
  starterTitle: { fontFamily: Fonts.textSemiBold, color: colors.ink, fontSize: 14, lineHeight: 19 },
  turn: { gap: 14 },
  user: {
    alignSelf: 'flex-end', maxWidth: '89%', borderRadius: 15, borderBottomRightRadius: 4,
    paddingHorizontal: 13, paddingVertical: 10, backgroundColor: colors.teal, gap: 2,
  },
  userActor: { fontFamily: Fonts.textMedium, fontSize: 11, color: '#b8e3dd' },
  userText: { fontFamily: Fonts.textRegular, color: colors.surface, fontSize: 14, lineHeight: 20 },
  assistant: { gap: 7 },
  actor: { fontFamily: Fonts.textSemiBold, fontSize: 12, color: colors.teal, paddingLeft: 2 },
  bubble: {
    alignSelf: 'flex-start', maxWidth: '100%', backgroundColor: colors.surface,
    borderColor: colors.line, borderWidth: 1, borderRadius: 14, borderTopLeftRadius: 4, padding: 12,
  },
  body: { fontFamily: Fonts.textRegular, color: colors.ink, fontSize: 14, lineHeight: 21 },
  small: { fontFamily: Fonts.textRegular, color: colors.muted, fontSize: 12, lineHeight: 17 },
  card: { backgroundColor: colors.surface, borderColor: colors.line, borderWidth: 1, borderRadius: 15, padding: 14, gap: 10 },
  warningCard: { backgroundColor: colors.amberPaper, borderColor: colors.amberLine },
  accentCard: { borderColor: colors.mintStrong },
  cardTitle: { fontFamily: Fonts.textSemiBold, color: colors.ink, fontSize: 17, lineHeight: 23 },
  bigAmount: { fontFamily: Fonts.displaySemiBold, color: colors.ink, fontSize: 30, lineHeight: 35, fontVariant: ['tabular-nums'] },
  inline: { flexDirection: 'row', alignItems: 'center', gap: 9 },
  cardIcon: {
    width: 37, height: 37, borderRadius: 11, backgroundColor: colors.mint, alignItems: 'center', justifyContent: 'center',
  },
  field: { gap: 2 },
  fieldValue: { fontFamily: Fonts.textMedium, color: colors.ink, fontSize: 13, lineHeight: 18 },
  requisites: { gap: 8, paddingTop: 9, borderTopColor: colors.line, borderTopWidth: 1 },
  statusBox: { backgroundColor: colors.mint, borderRadius: 10, padding: 10, gap: 3 },
  declineBox: { backgroundColor: '#fcebed' },
  statusTitle: { fontFamily: Fonts.textSemiBold, color: colors.teal, fontSize: 14, lineHeight: 20 },
  action: {
    minHeight: 40, borderRadius: 10, paddingHorizontal: 10, paddingVertical: 7, gap: 7,
    alignSelf: 'flex-start', flexDirection: 'row', alignItems: 'center', maxWidth: '100%',
  },
  actionText: { fontFamily: Fonts.textSemiBold, fontSize: 13, lineHeight: 18, flexShrink: 1 },
  primary: { backgroundColor: colors.teal },
  subtle: { backgroundColor: colors.mint },
  outline: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.mintStrong },
  pressed: { opacity: 0.72 },
  disabled: { opacity: 0.48 },
  challenge: { padding: 11, borderRadius: 11, backgroundColor: colors.paper, gap: 8 },
  challengeCode: { fontFamily: Fonts.displaySemiBold, color: colors.ink, fontSize: 27, letterSpacing: 4 },
  codeInput: {
    backgroundColor: colors.surface, color: colors.ink, borderWidth: 1, borderColor: colors.line, borderRadius: 9,
    minHeight: 44, padding: 10, fontFamily: Fonts.textMedium, fontSize: 17,
  },
  invalidInput: { borderColor: colors.danger },
  conditional: { gap: 8, padding: 11, borderRadius: 11, backgroundColor: colors.paper },
  event: { gap: 4, borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 8 },
  timeline: { gap: 8, padding: 10, backgroundColor: colors.paper, borderRadius: 10 },
  timelineRow: { flexDirection: 'row', gap: 8, alignItems: 'center' },
  timelineDot: { width: 7, height: 7, borderRadius: 4, backgroundColor: colors.teal },
  dangerDot: { backgroundColor: colors.danger },
  details: { gap: 8 },
  auditRow: { borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 9, gap: 4 },
  errorText: { fontFamily: Fonts.textMedium, color: colors.danger, fontSize: 13, lineHeight: 19 },
  loading: { gap: 8, alignSelf: 'flex-start', padding: 10 },
  composerArea: {
    backgroundColor: colors.surface, paddingHorizontal: 14, paddingTop: 9, gap: 7,
    borderTopColor: colors.line, borderTopWidth: 1,
  },
  composerTools: { flexDirection: 'row', flexWrap: 'wrap', gap: 5 },
  composer: {
    minHeight: 52, borderRadius: 13, padding: 4, gap: 5, borderColor: colors.line, borderWidth: 1,
    flexDirection: 'row', backgroundColor: colors.paper, alignItems: 'center',
  },
  input: { flex: 1, minHeight: 42, paddingHorizontal: 8, color: colors.ink, fontSize: 16, fontFamily: Fonts.textRegular },
  voiceStatus: { fontFamily: Fonts.textMedium, color: '#1b8a32', fontSize: 12, lineHeight: 17 },
  voiceButton: {
    width: 43, height: 43, borderRadius: 10, backgroundColor: '#eaf7ef',
    borderWidth: 1, borderColor: '#bfe6cd', alignItems: 'center', justifyContent: 'center',
  },
  voiceButtonActive: {
    backgroundColor: '#c92a42', borderColor: '#c92a42',
  },
  stopSquare: {
    width: 15, height: 15, borderRadius: 3, backgroundColor: C.white,
  },
  send: { width: 43, height: 43, borderRadius: 10, backgroundColor: colors.teal, alignItems: 'center', justifyContent: 'center' },
  sendDisabled: { backgroundColor: '#687e86' },
});

import { Image } from 'expo-image';
import { LinearGradient } from 'expo-linear-gradient';
import { ComponentRef, ComponentType, ReactNode, useEffect, useRef, useState } from 'react';
import {
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import type { SvgProps } from 'react-native-svg';
import { demoRequest, getDemoDocument, type DemoAccount, type DemoDocument, type DemoSession } from '../api/demo';
import PaymentChat from '../components/PaymentChat';
import { Images, SvgIcons } from '../assets/apkAssets';
import { C, styles as s } from '../styles';

type SvgIconComponent = ComponentType<SvgProps>;
type Tab = 'home' | 'docs' | 'create' | 'products' | 'info';

const money = new Intl.NumberFormat('ru-BY', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function statusColor({ status_id: status, declined }: DemoDocument) {
  if (declined) return C.error;
  if (status === 17041) return C.primary;
  if (status === 17010 || status === 17015 || status === 17020) return C.warning;
  return C.muted;
}

function displayDate(value: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  return match ? `${match[3]}.${match[2]}.${match[1]}` : value;
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : 'Связь со стендом недоступна';
}

interface PaymentItem {
  Icon: SvgIconComponent;
  title: string;
  sub?: string;
}

const RUB_PAYMENT_GROUPS: PaymentItem[][] = [
  [
    { Icon: SvgIcons.CaseIcon, title: 'Внутри РБ', sub: 'Внутри РБ' },
    { Icon: SvgIcons.CycleArrowsIcon, title: 'Между своими счетами' },
    { Icon: SvgIcons.LightningIcon, title: 'Мгновенный платеж', sub: '24/7 с комиссией' },
    { Icon: SvgIcons.EripIcon, title: 'ЕРИП', sub: 'Оплата госпошлины' },
  ],
  [{ Icon: SvgIcons.SalaryIcon, title: 'Зарплата', sub: 'Выплаты физическим лицам' }],
  [{ Icon: SvgIcons.CorpoCardIcon, title: 'Перевод на карту', sub: 'Для владельцев корпо карт' }],
];

const CURRENCY_PAYMENT_GROUPS: PaymentItem[][] = [
  [
    { Icon: SvgIcons.CurrencyInIcon, title: 'Валютный перевод', sub: 'За рубеж и внутри РБ' },
    { Icon: SvgIcons.CycleArrowsIcon, title: 'Обмен валют', sub: 'Покупка и продажа' },
  ],
];

const HOME_BANNERS: {
  title: string;
  image: number;
  Bg?: SvgIconComponent;
  solidColor?: string;
}[] = [
  { title: 'Узнать\nкредитные\nвозможности', image: Images.bannerCredits, solidColor: '#045770' },
  { title: 'Пакеты услуг', image: Images.bannerServicePackage, Bg: SvgIcons.BannerBg3 },
  { title: 'Депозиты', image: Images.bannerDeposits, Bg: SvgIcons.BannerBg1 },
  { title: 'Кредиты', image: Images.productCredit, Bg: SvgIcons.BannerBg2 },
];

const FINANCE_PRODUCTS = [
  { title: 'Депозиты', image: Images.productDeposit },
  { title: 'Кредиты', image: Images.productCredit },
  { title: 'Карты', image: Images.productCards },
  { title: 'Заявка на\nпродукт', image: Images.productRequest },
];

const SERVICE_PRODUCTS = [
  { title: 'Новый\nсчет', image: Images.productNewAccount },
  { title: 'Пакеты\nуслуг', image: Images.productServicePackages },
  { title: 'Выдача\nсправки', image: Images.productCertificate },
];

const BUSINESS_SERVICES: {
  title: string;
  sub: string;
  image: number;
  badge?: { label: string; color: string };
  opensRecipientCheck?: boolean;
}[] = [
  {
    title: 'Кредитные возможности',
    sub: 'Узнайте доступный кредитный лимит',
    image: Images.serviceCreditOffers,
    badge: { label: 'Новое', color: C.badgeNew },
  },
  {
    title: 'Проверка контрагента',
    sub: 'Сверьте УНП и реквизиты в чате',
    image: Images.serviceContragent,
    opensRecipientCheck: true,
  },
  {
    title: 'Зарплатный проект',
    sub: 'Зачисляйте зарплату на выгодных условиях',
    image: Images.serviceSalary,
  },
  {
    title: 'Торговый и интернет-эквайринг',
    sub: 'Решение для приема платежей',
    image: Images.serviceAcquiring,
    badge: { label: 'Хит', color: C.warning },
  },
  {
    title: 'Самоинкассация',
    sub: 'Пополняйте наличными в банкоматах без ожидания',
    image: Images.serviceSelfIncass,
  },
];

const LOGIN_TABS: {
  key: string;
  label: string;
  ActiveSvg: SvgIconComponent;
  DefaultSvg: SvgIconComponent;
}[] = [
  {
    key: 'login',
    label: 'Вход',
    ActiveSvg: SvgIcons.LoginTabEnterActive,
    DefaultSvg: SvgIcons.LoginTabEnterDefault,
  },
  {
    key: 'map',
    label: 'На карте',
    ActiveSvg: SvgIcons.LoginTabMapActive,
    DefaultSvg: SvgIcons.LoginTabMapDefault,
  },
  {
    key: 'contacts',
    label: 'Контакты',
    ActiveSvg: SvgIcons.LoginTabContactsActive,
    DefaultSvg: SvgIcons.LoginTabContactsDefault,
  },
  {
    key: 'rates',
    label: 'Курсы',
    ActiveSvg: SvgIcons.LoginTabCoursesActive,
    DefaultSvg: SvgIcons.LoginTabCoursesDefault,
  },
];

const MAIN_TABS: {
  key: Tab;
  label: string;
  Icon: SvgIconComponent;
  isCreate?: boolean;
}[] = [
  { key: 'home', label: 'Главная', Icon: SvgIcons.TabHome },
  { key: 'docs', label: 'Документы', Icon: SvgIcons.TabDocs },
  { key: 'create', label: 'Создать', Icon: SvgIcons.TabCreate, isCreate: true },
  { key: 'products', label: 'Продукты', Icon: SvgIcons.TabProducts },
  { key: 'info', label: 'Инфо', Icon: SvgIcons.TabInfo },
];

/* ---------- Общие компоненты ---------- */
function AmbientBackground() {
  return (
    <View style={s.ambientWrap}>
      <View style={s.blobTopMint} />
      <View style={s.blobLeftPink} />
      <View style={s.blobRightCyan} />
    </View>
  );
}

function OrgAvatar({ isIp, size = 34 }: { isIp?: boolean; size?: number }) {
  if (isIp) {
    return (
      <View style={[s.orgIpBadge, { width: size, height: size, borderRadius: size / 2 }]}>
        <Text style={s.orgIpBadgeText}>Б</Text>
      </View>
    );
  }
  return <SvgIcons.AvatarSmile width={size} height={size} />;
}

function OrgRow({
  orgLabel,
  isIp,
  onPress,
  rightContent,
}: {
  orgLabel: string;
  isIp: boolean;
  onPress: () => void;
  rightContent: ReactNode;
}) {
  return (
    <View style={s.orgRow}>
      <Pressable
        style={s.orgButton}
        onPress={onPress}
        accessibilityRole="button"
        accessibilityLabel="Выбрать организацию"
      >
        <OrgAvatar isIp={isIp} size={34} />
        <Text style={s.orgName} numberOfLines={1}>
          {orgLabel}
        </Text>
        <SvgIcons.ChevronDown width={14} height={14} color={C.textSecondary} />
      </Pressable>
      {rightContent}
    </View>
  );
}

function Segments({
  items,
  value,
  onChange,
  outer,
}: {
  items: string[];
  value: string;
  onChange: (v: string) => void;
  outer?: boolean;
}) {
  return (
    <View style={outer ? s.segmentsOuter : s.segments}>
      {items.map((item) => {
        const active = value === item;
        return (
          <Pressable
            key={item}
            onPress={() => onChange(item)}
            style={[s.segment, active && s.segmentActive]}
            accessibilityRole="tab"
          >
            <Text style={[s.segmentText, active && s.segmentTextActive]}>{item}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

function PaymentOrInfoRow({
  Icon,
  title,
  sub,
  onPress,
  divider,
  iconColor = C.primary,
}: {
  Icon: SvgIconComponent;
  title: string;
  sub?: string;
  onPress?: () => void;
  divider?: boolean;
  iconColor?: string;
}) {
  return (
    <Pressable
      style={({ pressed }) => [s.row, divider && s.rowDivider, pressed && s.pressed]}
      onPress={onPress}
      accessibilityRole="button"
    >
      <Icon width={24} height={24} color={iconColor} />
      <View style={s.flex}>
        <Text style={s.rowTitle}>{title}</Text>
        {!!sub && <Text style={s.muted}>{sub}</Text>}
      </View>
    </Pressable>
  );
}

function MainBottomBar({
  active,
  onPress,
}: {
  active: Tab;
  onPress: (key: Tab) => void;
}) {
  const insets = useSafeAreaInsets();
  return (
    <View style={[s.bottomBar, { paddingBottom: Math.max(insets.bottom, 10) }]}>
      {MAIN_TABS.map(({ key, label, Icon, isCreate }) => {
        const isActive = active === key;
        const tint = isActive ? C.primaryAccent : C.bottomBarInactive;
        return (
          <Pressable
            key={key}
            style={s.barItem}
            onPress={() => onPress(key)}
            accessibilityRole="tab"
            accessibilityLabel={label}
          >
            {isCreate ? (
              <View style={[s.barPlusBox, { backgroundColor: tint }]}>
                <Icon width={18} height={18} color={C.bottomBarBg} />
              </View>
            ) : (
              <Icon width={24} height={24} color={tint} />
            )}
            <Text style={[s.barLabel, isActive && s.barLabelActive]} numberOfLines={1}>
              {label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

/* ---------- Вход (скриншот 13.18.22) ---------- */
function LoginScreen({ onEnter, busy, error }: { onEnter: () => void; busy: boolean; error: string | null }) {
  const insets = useSafeAreaInsets();
  const [tab, setTab] = useState('login');

  return (
    <View style={s.loginScreen}>
      <ScrollView
        contentContainerStyle={[s.grow, { paddingTop: Math.max(insets.top, 12) }]}
        keyboardShouldPersistTaps="handled"
        bounces={false}
      >
        <View style={s.loginTopBar}>
          <Pressable onPress={onEnter} disabled={busy} accessibilityRole="button">
            <Text style={s.demoLink}>Демо</Text>
          </Pressable>
        </View>

        <View style={s.logoBox}>
          <SvgIcons.LogoSberColor width={219} height={36} />
        </View>

        {tab === 'login' ? (
          <View style={s.loginContent}>
            <Pressable
              style={({ pressed }) => [s.primaryButton, pressed && s.pressed]}
              onPress={onEnter}
              disabled={busy}
              accessibilityRole="button"
            >
              <Text style={s.primaryButtonText}>{busy ? 'Подключение…' : 'Войти в демо'}</Text>
            </Pressable>

            {error && <Text accessibilityRole="alert" style={{ color: C.error }}>{error}</Text>}
          </View>
        ) : (
          <View style={s.empty}>
            <SvgIcons.SettingsIcon width={48} height={48} color={C.primary} />
            <Text style={s.muted}>Раздел в разработке</Text>
          </View>
        )}
      </ScrollView>

      <View style={[s.bottomBar, { paddingBottom: Math.max(insets.bottom, 6) }]}>
        {LOGIN_TABS.map(({ key, label, ActiveSvg, DefaultSvg }) => {
          const isActive = tab === key;
          const TabSvg = isActive ? ActiveSvg : DefaultSvg;
          return (
            <Pressable
              key={key}
              style={s.loginBarItem}
              onPress={() => setTab(key)}
              accessibilityRole="tab"
              accessibilityLabel={label}
            >
              <TabSvg width={86} height={58} />
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

/* ---------- Главная (скриншоты 13.18.24, 13.18.28, 13.18.39) ---------- */
function HomeTab({
  orgShort,
  isIp,
  accounts,
  accountError,
  openOrg,
  openDocs,
  openCreate,
}: {
  orgShort: string;
  isIp: boolean;
  accounts: DemoAccount[] | null;
  accountError: string | null;
  openOrg: () => void;
  openDocs: () => void;
  openCreate: () => void;
}) {
  const insets = useSafeAreaInsets();
  const pagerRef = useRef<ComponentRef<typeof ScrollView>>(null);
  const [pagerWidth, setPagerWidth] = useState(400);
  const [page, setPage] = useState(0);
  const [filter, setFilter] = useState('Все');
  const CardBg = SvgIcons.CardBgByn;

  return (
    <ScrollView contentContainerStyle={s.scrollBottom} showsVerticalScrollIndicator={false}>
      <View
        style={[s.heroCard, { paddingTop: Math.max(insets.top, 12) }]}
        onLayout={(e) => {
          const w = e.nativeEvent.layout.width;
          if (w > 0 && w !== pagerWidth) setPagerWidth(w);
        }}
      >
        <View style={[StyleSheet.absoluteFill, { opacity: page === 0 ? 0.42 : 0.72 }]} pointerEvents="none">
          <CardBg width="100%" height="100%" preserveAspectRatio="xMidYMid slice" />
        </View>
        <LinearGradient
          colors={['rgba(238,243,255,0)', 'rgba(238,243,255,0.65)']}
          style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: 34 }}
          pointerEvents="none"
        />

        <OrgRow
          orgLabel={orgShort}
          isIp={isIp}
          onPress={openOrg}
          rightContent={
            <>
              <Pressable style={s.circleIconBtn} accessibilityRole="button" accessibilityLabel="Настройки">
                <SvgIcons.SettingsIcon width={20} height={20} color={C.text} />
              </Pressable>
              <Pressable style={s.circleIconBtn} accessibilityRole="button" accessibilityLabel="Уведомления">
                <SvgIcons.BellIcon width={20} height={20} color={C.text} />
              </Pressable>
            </>
          }
        />

        <ScrollView
          ref={pagerRef}
          horizontal
          pagingEnabled
          showsHorizontalScrollIndicator={false}
          style={s.pager}
          onMomentumScrollEnd={(e) =>
            setPage(Math.round(e.nativeEvent.contentOffset.x / Math.max(pagerWidth, 1)))
          }
        >
          {!accounts?.length && (
            <View style={[s.account, { width: pagerWidth }]}>
              <Text style={s.accountTitle}>{accountError ?? (accounts ? 'Нет расчётных счетов' : 'Загружаем счета…')}</Text>
            </View>
          )}
          {accounts?.map((a) => (
            <View key={a.number} style={[s.account, { width: pagerWidth }]}>
              <Text style={s.accountTitle}>Текущий (расчетный) счет</Text>
              <View style={s.accountNumRow}>
                <Text style={s.accountNumber}>{a.number.match(/.{1,4}/g)?.join(' ')}</Text>
                <SvgIcons.CopyIcon width={14} height={14} color={C.muted} />
              </View>
              <Text style={s.balance}>
                {a.balance_cents == null ? '—' : money.format(a.balance_cents / 100)} <Text style={s.currency}>{a.currency}</Text>
              </Text>
              <View style={s.actions}>
                <Pressable style={({ pressed }) => [s.actionTile, pressed && s.pressed]}>
                  <SvgIcons.ShareIcon width={22} height={22} color={C.text} />
                  <Text style={s.actionText}>Реквизиты</Text>
                </Pressable>
                <Pressable style={({ pressed }) => [s.actionTile, pressed && s.pressed]} onPress={openDocs} accessibilityRole="button">
                  <SvgIcons.ReferenceIcon width={22} height={22} color={C.text} />
                  <Text style={s.actionText}>Документы</Text>
                </Pressable>
              </View>
            </View>
          ))}
        </ScrollView>

        <View style={s.dotsWrap}>
          <View style={s.dotsPill}>
            {accounts?.map((a, i) => (
              <Pressable
                key={a.number}
                onPress={() => {
                  setPage(i);
                  pagerRef.current?.scrollTo({ x: i * pagerWidth, animated: true });
                }}
                accessibilityRole="button"
                accessibilityLabel={`Счёт •${a.number.slice(-4)}`}
                style={[s.dot, i === page && s.dotActive]}
              />
            ))}
          </View>
        </View>
      </View>

      {accountError && accounts?.length ? (
        <View style={s.card}>
          <Text accessibilityRole="alert" style={{ color: C.error }}>{accountError}</Text>
        </View>
      ) : null}

      <View style={s.quickRow}>
        <Pressable style={({ pressed }) => [s.quick, pressed && s.pressed]} onPress={openDocs}>
          <SvgIcons.ToSignIcon width={30} height={30} />
          <View style={s.flex}>
            <Text style={s.quickTitle}>На подпись</Text>
          </View>
        </Pressable>
        <Pressable style={({ pressed }) => [s.quick, pressed && s.pressed]}>
          <SvgIcons.LetterTemplatesIcon width={26} height={26} />
          <Text style={[s.quickTitle, s.flex]}>Переписка</Text>
        </Pressable>
      </View>

      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={s.banners}>
        {HOME_BANNERS.map((b) => (
          <Pressable
            key={b.title}
            style={[s.banner, b.solidColor ? { backgroundColor: b.solidColor } : null]}
          >
            {!!b.Bg && (
              <View style={StyleSheet.absoluteFill} pointerEvents="none">
                <b.Bg width="100%" height="100%" preserveAspectRatio="none" />
              </View>
            )}
            <Text style={s.bannerText}>{b.title}</Text>
            <Image source={b.image} style={s.bannerImg} contentFit="contain" />
          </Pressable>
        ))}
      </ScrollView>

      <View style={s.card}>
        <View style={s.sectionRow}>
          <View style={s.sectionHeaderLeft}>
            <SvgIcons.CycleArrowsIcon width={18} height={18} />
            <Text style={s.sectionOverline}>ОПЕРАЦИИ ПО СЧЕТАМ</Text>
          </View>
          <SvgIcons.FilterIcon width={20} height={20} color={C.primary} />
        </View>
        <Text style={[s.muted, { marginLeft: 26, marginTop: 2 }]}>За все время</Text>
        <Segments items={['Все', 'Поступления', 'Списания']} value={filter} onChange={setFilter} />
        <View style={s.emptyBlock}>
          <Image source={Images.emptyFolder} style={s.emptyFolderImg} contentFit="contain" />
          <Text style={s.emptyTitle}>Операции не найдены</Text>
          <Pressable onPress={openCreate}>
            <Text style={s.link}>Создать платеж</Text>
          </Pressable>
        </View>
      </View>
    </ScrollView>
  );
}

/* ---------- Документы (скриншот 13.18.30) ---------- */
function DocsTab({ sourceId, closeSource, openSource }: {
  sourceId: number | null;
  closeSource: () => void;
  openSource: (id: number) => void;
}) {
  const insets = useSafeAreaInsets();
  const [filter, setFilter] = useState('Все');
  const [documents, setDocuments] = useState<DemoDocument[]>([]);
  const [source, setSource] = useState<DemoDocument | null>(null);
  const [nextOffset, setNextOffset] = useState<number | null>(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const listRequest = useRef(0);
  const declinedOnly = filter === 'Отклонённые';

  const loadPage = async (offset: number) => {
    const request = ++listRequest.current;
    setBusy(true);
    setError(null);
    try {
      const result = await demoRequest<{ documents: DemoDocument[]; next_offset: number | null }>(
        `/api/documents?limit=20&offset=${offset}${declinedOnly ? '&declined=true' : ''}`,
      );
      if (request !== listRequest.current) return;
      setDocuments((current) => offset === 0 ? result.documents : [
        ...current, ...result.documents.filter((item) => !current.some((doc) => doc.id === item.id)),
      ]);
      setNextOffset(result.next_offset);
    } catch (reason) {
      if (request === listRequest.current) setError(errorMessage(reason));
    } finally {
      if (request === listRequest.current) setBusy(false);
    }
  };

  useEffect(() => {
    if (sourceId !== null) return;
    setDocuments([]);
    setNextOffset(0);
    void loadPage(0);
    return () => { listRequest.current += 1; };
  }, [sourceId, declinedOnly]);

  useEffect(() => {
    if (sourceId === null) return;
    let active = true;
    setSource(null);
    setError(null);
    getDemoDocument(sourceId).then(
      (document) => { if (active) setSource(document); },
      (reason) => { if (active) setError(errorMessage(reason)); },
    );
    return () => { active = false; };
  }, [sourceId, retry]);

  const list = documents.filter((doc) =>
    filter === 'Все' || (declinedOnly && doc.declined) || (filter === 'Исполненные' && doc.status_id === 17041) ||
      (filter === 'На подпись' && (doc.status_id === 17010 || doc.status_id === 17015)),
  );
  const renderDocument = (doc: DemoDocument, detail = false) => (
    <>
      <View style={s.statusRow}>
        <View style={[s.statusDot, { backgroundColor: statusColor(doc) }]} />
        <Text style={[s.statusText, { color: statusColor(doc) }]}>{doc.declined ? 'Отклонён' : doc.status_name ?? 'Документ'}</Text>
      </View>
      {doc.declined && doc.business_description && <Text style={{ color: C.error }}>{doc.business_description}</Text>}
      <Text style={s.docSum}>
        {doc.amount_cents == null ? '—' : money.format(doc.amount_cents / 100)}
        {doc.currency && <Text style={s.docSumCur}> {doc.currency}</Text>}
      </Text>
      <Text style={s.docTitle}>{doc.recipient_name ?? 'Платёжное поручение'}</Text>
      {doc.document_date && <Text style={s.muted}>Дата документа {displayDate(doc.document_date)}</Text>}
      {doc.execution_date && <Text style={s.muted}>Исполнен {displayDate(doc.execution_date)}</Text>}
      {detail && (
        <View style={{ marginTop: 16, gap: 8 }}>
          {doc.purpose && <Text style={{ color: C.text }}>{doc.purpose}</Text>}
          <Text style={s.muted}>Запись в архиве №{doc.id}</Text>
          {doc.document_number && <Text style={s.muted}>Номер поручения {doc.document_number}</Text>}
          {doc.payer_account && <Text selectable style={s.muted}>Счёт списания {doc.payer_account}</Text>}
          {doc.recipient_account && <Text selectable style={s.muted}>Счёт получателя {doc.recipient_account}</Text>}
          {doc.recipient_unp && <Text selectable style={s.muted}>УНП получателя {doc.recipient_unp}</Text>}
          {doc.recipient_bic && <Text selectable style={s.muted}>БИК {doc.recipient_bic}</Text>}
        </View>
      )}
    </>
  );

  return (
    <ScrollView
      contentContainerStyle={[s.scrollBottom, { paddingTop: Math.max(insets.top, 14) }]}
      showsVerticalScrollIndicator={false}
    >
      <View style={s.topTitleRow}>
        <Text accessibilityRole="header" style={s.screenTitle}>
          {sourceId === null ? 'Статусы документов' : 'Платёжное поручение'}
        </Text>
      </View>
      {sourceId !== null ? (
        <>
          <Pressable accessibilityRole="button" onPress={closeSource} style={s.card}>
            <Text style={s.link}>К списку документов</Text>
          </Pressable>
          <View style={s.card}>
            {source?.id === sourceId ? renderDocument(source, true) : !error && <Text style={s.muted}>Загружаем документ…</Text>}
          </View>
          {error && (
            <Pressable accessibilityRole="button" onPress={() => setRetry(retry + 1)} style={s.card}>
              <Text accessibilityRole="alert" style={{ color: C.error }}>{error}</Text>
              <Text style={s.link}>Повторить загрузку</Text>
            </Pressable>
          )}
        </>
      ) : (
        <>
          <View style={[s.chipsRow, { flexWrap: 'wrap' }]}>
            {['Все', 'Исполненные', 'На подпись', 'Отклонённые'].map((chip) => (
              <Pressable
                key={chip}
                style={[s.chip, filter === chip && s.chipActive]}
                onPress={() => setFilter(chip)}
                accessibilityRole="button"
                accessibilityState={{ selected: filter === chip }}
              >
                <Text style={[s.chipText, filter === chip && s.chipTextActive]}>{chip}</Text>
              </Pressable>
            ))}
          </View>
          {list.map((doc) => (
            <Pressable key={doc.id} style={s.card} accessibilityRole="button" onPress={() => openSource(doc.id)}>
              {renderDocument(doc)}
            </Pressable>
          ))}
          {!busy && !error && !list.length && nextOffset === null && (
            <View style={s.card}><Text style={s.muted}>Документы не найдены</Text></View>
          )}
          {error && <View style={s.card}><Text accessibilityRole="alert" style={{ color: C.error }}>{error}</Text></View>}
          {(busy || nextOffset !== null) && (
            <Pressable accessibilityRole="button" disabled={busy} onPress={() => void loadPage(nextOffset ?? 0)} style={s.card}>
              <Text style={s.link}>{busy ? 'Загружаем…' : error ? 'Повторить загрузку' : 'Показать ещё'}</Text>
            </Pressable>
          )}
        </>
      )}
    </ScrollView>
  );
}

/* ---------- Создать / Платежи (скриншот 13.18.32) ---------- */
function CreateTab() {
  const insets = useSafeAreaInsets();
  const [type, setType] = useState('Рублевые');
  const groups = type === 'Рублевые' ? RUB_PAYMENT_GROUPS : CURRENCY_PAYMENT_GROUPS;

  return (
    <ScrollView
      contentContainerStyle={[s.scrollBottom, { paddingTop: Math.max(insets.top, 14) }]}
      showsVerticalScrollIndicator={false}
    >
      <View style={s.topTitleRow}>
        <Text style={s.screenTitle}>Платежи</Text>
      </View>

      <Segments items={['Рублевые', 'Валютные']} value={type} onChange={setType} outer />

      {groups.map((group, gi) => (
        <View key={gi} style={s.card}>
          {group.map((item, idx) => (
            <PaymentOrInfoRow
              key={item.title}
              Icon={item.Icon}
              title={item.title}
              sub={item.sub}
              divider={idx < group.length - 1}
            />
          ))}
        </View>
      ))}
    </ScrollView>
  );
}

/* ---------- Продукты и сервисы (скриншоты 13.18.34, 13.18.40) ---------- */
function ProductsTab({ openRecipientCheck }: { openRecipientCheck: () => void }) {
  const insets = useSafeAreaInsets();

  return (
    <ScrollView
      contentContainerStyle={[s.scrollBottom, { paddingTop: Math.max(insets.top, 14) }]}
      showsVerticalScrollIndicator={false}
    >
      <View style={s.topTitleRow}>
        <Text style={s.screenTitle}>Продукты и сервисы</Text>
      </View>

      <View style={s.card}>
        <View style={s.sectionHeaderLeft}>
          <SvgIcons.DollarBagIcon width={18} height={18} />
          <Text style={s.sectionOverlineMuted}>ФИНАНСЫ</Text>
        </View>
        <View style={s.grid2}>
          {FINANCE_PRODUCTS.map((item) => (
            <Pressable key={item.title} style={({ pressed }) => [s.tile2, pressed && s.pressed]}>
              <Text style={s.tileTitle}>{item.title}</Text>
              <Image source={item.image} style={s.tileImg2} contentFit="contain" />
            </Pressable>
          ))}
        </View>
      </View>

      <View style={s.card}>
        <View style={s.sectionHeaderLeft}>
          <SvgIcons.CaseIcon width={18} height={18} color={C.muted} />
          <Text style={s.sectionOverlineMuted}>ОБСЛУЖИВАНИЕ</Text>
        </View>
        <View style={s.grid3}>
          {SERVICE_PRODUCTS.map((item) => (
            <Pressable key={item.title} style={({ pressed }) => [s.tile3, pressed && s.pressed]}>
              <Text style={s.tileTitle}>{item.title}</Text>
              <Image source={item.image} style={s.tileImg3} contentFit="contain" />
            </Pressable>
          ))}
        </View>
      </View>

      <View style={s.outsideSectionHeader}>
        <SvgIcons.HandshakeIcon width={18} height={18} color={C.muted} />
        <Text style={s.sectionOverlineMuted}>СЕРВИСЫ ДЛЯ БИЗНЕСА</Text>
      </View>

      {BUSINESS_SERVICES.map((svc) => (
        <View key={svc.title} style={s.serviceCardWrap}>
          {!!svc.badge && (
            <View style={[s.badgePill, { backgroundColor: svc.badge.color }]}>
              <Text style={s.badgeText}>{svc.badge.label}</Text>
            </View>
          )}
          <Pressable style={({ pressed }) => [s.serviceCard, pressed && s.pressed]}
            accessibilityRole={svc.opensRecipientCheck ? 'button' : undefined}
            onPress={svc.opensRecipientCheck ? openRecipientCheck : undefined}
          >
            <Image source={svc.image} style={s.serviceImg} contentFit="cover" />
            <View style={s.flex}>
              <Text style={s.serviceTitle} numberOfLines={1}>
                {svc.title}
              </Text>
              <Text style={s.muted}>{svc.sub}</Text>
            </View>
          </Pressable>
        </View>
      ))}
    </ScrollView>
  );
}

/* ---------- Инфо (скриншот 13.18.42) ---------- */
function InfoTab({
  orgName,
  isIp,
  openOrg,
  logout,
  openChat,
}: {
  orgName: string;
  isIp: boolean;
  openOrg: () => void;
  logout: () => void;
  openChat: () => void;
}) {
  const insets = useSafeAreaInsets();

  return (
    <ScrollView
      contentContainerStyle={[s.scrollBottom, { paddingTop: Math.max(insets.top, 12) }]}
      showsVerticalScrollIndicator={false}
    >
      <OrgRow
        orgLabel={orgName}
        isIp={isIp}
        onPress={openOrg}
        rightContent={
          <Pressable
            onPress={logout}
            accessibilityRole="button"
            accessibilityLabel="Выйти"
            style={({ pressed }) => pressed && s.pressed}
          >
            <SvgIcons.ExitCircleIcon width={36} height={36} />
          </Pressable>
        }
      />

      <LinearGradient
        colors={['#034a59', '#107f8c', '#024653']}
        start={{ x: 0, y: 0 }}
        end={{ x: 1, y: 1 }}
        style={s.promo}
      >
        <View style={s.promoIconsRow}>
          <Image source={Images.owl} style={s.promoEmojiIcon} contentFit="contain" />
          <Image source={Images.student} style={s.promoEmojiIcon} contentFit="contain" />
          <Image source={Images.books} style={s.promoEmojiIcon} contentFit="contain" />
        </View>
        <Text style={s.promoTitle}>Стань экспертом СберБизнеса</Text>
        <Text style={s.promoSub}>Узнай все возможности приложения</Text>
      </LinearGradient>

      <View style={s.card}>
        <View style={[s.sectionHeaderLeft, { marginBottom: 6 }]}>
          <SvgIcons.CaseIcon width={18} height={18} color={C.muted} />
          <Text style={s.sectionOverlineMuted}>УПРАВЛЕНИЕ</Text>
        </View>
        <PaymentOrInfoRow Icon={SvgIcons.UserIcon} title="Профиль организации" divider />
        <PaymentOrInfoRow Icon={SvgIcons.MagazineIcon} title="Журнал действий" />
      </View>

      <View style={s.card}>
        <View style={[s.sectionHeaderLeft, { marginBottom: 6 }]}>
          <SvgIcons.ContactsIcon width={18} height={18} />
          <Text style={s.sectionOverlineMuted}>ОБРАТНАЯ СВЯЗЬ</Text>
        </View>
        <PaymentOrInfoRow
          Icon={SvgIcons.ChatIcon}
          title="Написать в чат"
          onPress={openChat}
          divider
        />
        <PaymentOrInfoRow Icon={SvgIcons.LetterIcon} title="Переписка с банком" divider />
        <PaymentOrInfoRow Icon={SvgIcons.LetterTemplatesIcon} title="Шаблоны писем" divider />
        <PaymentOrInfoRow Icon={SvgIcons.StarFilledIcon} title="Оценить приложение" divider />
        <PaymentOrInfoRow Icon={SvgIcons.ContactsIcon} title="Контакты" />
      </View>
    </ScrollView>
  );
}

/* ---------- Корневой экран ---------- */
export default function HomeScreen() {
  const insets = useSafeAreaInsets();
  const [session, setSession] = useState<DemoSession | null>(null);
  const [busy, setBusy] = useState(true);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>('home');
  const [orgOpen, setOrgOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [recipientCheckRequest, setRecipientCheckRequest] = useState(0);
  const [sourceId, setSourceId] = useState<number | null>(null);
  const [accounts, setAccounts] = useState<DemoAccount[] | null>(null);
  const [accountError, setAccountError] = useState<string | null>(null);
  const activeOrg = session?.profile;

  useEffect(() => {
    let active = true;
    demoRequest<DemoSession>('/api/session').then(
      (value) => { if (active) setSession(value); },
      () => undefined,
    ).finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!activeOrg || tab !== 'home' || chatOpen) return;
    let active = true;
    setAccountError(null);
    demoRequest<{ accounts: DemoAccount[] }>('/api/accounts').then(
      (value) => { if (active) setAccounts(value.accounts); },
      (reason) => { if (active) setAccountError(errorMessage(reason)); },
    );
    return () => { active = false; };
  }, [activeOrg, tab, chatOpen]);

  const enter = async (clientId?: number) => {
    if (busy) return;
    setBusy(true);
    setSessionError(null);
    try {
      const value = await demoRequest<DemoSession>('/api/session', clientId ? { client_id: clientId } : {});
      setAccounts(null);
      setAccountError(null);
      setSourceId(null);
      setRecipientCheckRequest(0);
      setSession(value);
      setTab('home');
      setOrgOpen(false);
    } catch (reason) {
      setSessionError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  };

  const logout = async () => {
    if (busy) return;
    setBusy(true);
    setSessionError(null);
    try {
      await demoRequest('/api/session/logout', {});
      setSession(null);
      setChatOpen(false);
    } catch (reason) {
      setSessionError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  };

  const selectTab = (next: Tab) => {
    setSourceId(null);
    setTab(next);
  };
  const openSource = (id: number) => {
    setSourceId(id);
    setTab('docs');
    setChatOpen(false);
  };

  return (
    <View style={s.webRoot}>
      <View style={s.appFrame}>
        {!activeOrg ? (
          <LoginScreen onEnter={() => void enter()} busy={busy} error={sessionError} />
        ) : (
          <View style={s.screen}>
            <AmbientBackground />
            {sessionError && !orgOpen && (
              <Text accessibilityRole="alert" style={{ color: C.error, padding: 12 }}>{sessionError}</Text>
            )}
            <View style={s.flex}>
              {tab === 'home' && (
                <HomeTab
                  key={activeOrg.id}
                  orgShort={activeOrg.name}
                  isIp={activeOrg.is_ip}
                  accounts={accounts}
                  accountError={accountError}
                  openOrg={() => setOrgOpen(true)}
                  openDocs={() => selectTab('docs')}
                  openCreate={() => selectTab('create')}
                />
              )}
              {tab === 'docs' && <DocsTab sourceId={sourceId} closeSource={() => setSourceId(null)} openSource={openSource} />}
              {tab === 'create' && <CreateTab />}
              {tab === 'products' && <ProductsTab openRecipientCheck={() => {
                setRecipientCheckRequest((current) => current + 1);
                setChatOpen(true);
              }} />}
              {tab === 'info' && (
                <InfoTab
                  orgName={activeOrg.name}
                  isIp={activeOrg.is_ip}
                  openOrg={() => setOrgOpen(true)}
                  logout={() => void logout()}
                  openChat={() => setChatOpen(true)}
                />
              )}

              <Pressable
                style={({ pressed }) => [s.fab, pressed && s.pressed]}
                onPress={() => setChatOpen(true)}
                accessibilityRole="button"
                accessibilityLabel="Открыть чат"
              >
                <SvgIcons.ChatFabIcon width={24} height={24} color={C.primary} />
              </Pressable>
            </View>

            <MainBottomBar active={tab} onPress={selectTab} />

            <Modal visible={orgOpen} transparent animationType="slide" onRequestClose={() => setOrgOpen(false)}>
              <View style={s.overlay}>
                <Pressable style={StyleSheet.absoluteFill} onPress={() => setOrgOpen(false)} accessibilityLabel="Закрыть выбор организации" />
                <View style={[s.sheet, { paddingBottom: insets.bottom + 24, maxHeight: '80%' }]}>
                  <View style={s.handle} />
                  <Text style={s.sheetTitle}>Выберите организацию</Text>
                  {sessionError && <Text accessibilityRole="alert" style={{ color: C.error }}>{sessionError}</Text>}
                  <ScrollView keyboardShouldPersistTaps="handled">
                    {session.profiles.map((item) => (
                      <Pressable
                        key={item.id}
                        style={({ pressed }) => [s.orgOptionRow, pressed && s.pressed]}
                        onPress={() => item.id === activeOrg.id ? setOrgOpen(false) : void enter(item.id)}
                        disabled={busy}
                        accessibilityRole="button"
                        accessibilityState={{ selected: item.id === activeOrg.id }}
                      >
                        <OrgAvatar isIp={item.is_ip} size={34} />
                        <Text style={s.orgOptionText}>{item.name}</Text>
                        {item.id === activeOrg.id && <SvgIcons.CheckMarkIcon width={22} height={22} />}
                      </Pressable>
                    ))}
                  </ScrollView>
                </View>
              </View>
            </Modal>

            <PaymentChat
              key={activeOrg.id}
              clientId={activeOrg.id}
              visible={chatOpen}
              recipientCheckRequest={recipientCheckRequest}
              onClose={() => setChatOpen(false)}
              onOpenDocument={openSource}
            />
          </View>
        )}
      </View>
    </View>
  );
}

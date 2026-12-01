import { Image } from 'expo-image';
import { LinearGradient } from 'expo-linear-gradient';
import { ComponentRef, ComponentType, ReactNode, useRef, useState } from 'react';
import {
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import type { SvgProps } from 'react-native-svg';
import { Images, SvgIcons } from '../assets/apkAssets';
import { C, styles as s } from '../styles';

type SvgIconComponent = ComponentType<SvgProps>;
type Tab = 'home' | 'docs' | 'create' | 'products' | 'info';

/* ---------- Демо-данные (синхронизированы со скриншотами СберБизнеса) ---------- */
const ORGS = [
  { id: 'ul', name: 'DEMO ЮРИДИЧЕСКОЕ ЛИЦО', short: 'DEMO ЮРИДИЧ...', isIp: false },
  { id: 'ip', name: 'DEMO ИНДИВИДУАЛЬНЫЙ ПРЕДПРИНИМАТЕЛЬ', short: 'DEMO ИП...', isIp: true },
];

const ACCOUNTS = [
  {
    id: '1',
    name: 'крутой',
    number: 'BY51 BPSB 3012 2222 2222 2933 2222',
    sum: '200,00',
    cur: 'BYN',
    Bg: SvgIcons.CardBgByn,
  },
  {
    id: '2',
    name: 'Мой основной',
    number: 'BY63 BPSB 3012 0000 0000 0643 0000',
    sum: '3 000,00',
    cur: 'RUB',
    Bg: SvgIcons.CardBgRub,
  },
  {
    id: '3',
    name: 'Валютный',
    number: 'BY42 BPSB 3012 0000 0000 0150 0000',
    sum: '150,00',
    cur: 'USD',
    Bg: SvgIcons.CardBgUsd,
  },
];

const DOCS = [
  {
    id: '1',
    status: 'Черновик',
    filterKey: 'Черновик',
    color: C.muted,
    sum: '0,00',
    cur: 'BYN',
    title: 'ПЛАТЕЖНОЕ ПОРУЧЕНИЕ (BYN) ВНУТРИ РБ',
  },
  {
    id: '2',
    status: 'Черновик',
    filterKey: 'Черновик',
    color: C.muted,
    sum: '0,00',
    cur: 'BYN',
    title: "ВЫПЛАТЫ ФИЗИЧЕСКИМ ЛИЦАМ (ПО ДОГОВОРУ С БАНКОМ)\nОАО 'СБЕР БАНК' Г.МИНСК",
  },
  {
    id: '3',
    status: 'Черновики',
    filterKey: 'Черновик',
    color: C.muted,
    sum: '0,00',
    cur: '',
    title: 'ПЕРЕВОД НА КОРПОРАТИВНЫЕ КАРТЫ',
    sub: 'На счет: BY83 BPSB 3012 8888 8888 0933 0000',
  },
  {
    id: '4',
    status: 'На подпись',
    filterKey: 'На подпись',
    color: C.warning,
    sum: '25,00',
    cur: 'BYN',
    title: 'ВЫПЛАТЫ ФИЗИЧЕСКИМ ЛИЦАМ',
  },
  {
    id: '5',
    status: 'Исполнен',
    filterKey: 'Исполненные',
    color: C.primary,
    sum: '10,00',
    cur: 'BYN',
    title: 'ПЕРЕВОД НА КОРПОРАТИВНЫЕ КАРТЫ',
  },
];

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
}[] = [
  {
    title: 'Кредитные возможности',
    sub: 'Узнайте доступный кредитный лимит',
    image: Images.serviceCreditOffers,
    badge: { label: 'Новое', color: C.badgeNew },
  },
  {
    title: 'Проверка контрагента',
    sub: 'Проверяйте, а не рискуйте',
    image: Images.serviceContragent,
    badge: { label: 'Хит', color: C.warning },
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
function LoginScreen({ onEnter }: { onEnter: () => void }) {
  const insets = useSafeAreaInsets();
  const [hidden, setHidden] = useState(true);
  const [tab, setTab] = useState('login');

  return (
    <View style={s.loginScreen}>
      <ScrollView
        contentContainerStyle={[s.grow, { paddingTop: Math.max(insets.top, 12) }]}
        keyboardShouldPersistTaps="handled"
        bounces={false}
      >
        <View style={s.loginTopBar}>
          <Pressable onPress={onEnter} accessibilityRole="button">
            <Text style={s.demoLink}>Демо</Text>
          </Pressable>
        </View>

        <View style={s.logoBox}>
          <SvgIcons.LogoSberColor width={219} height={36} />
        </View>

        {tab === 'login' ? (
          <View style={s.loginContent}>
            <View style={s.inputBox}>
              <TextInput
                style={s.input}
                placeholder="Логин"
                placeholderTextColor={C.muted}
                autoCapitalize="none"
              />
            </View>
            <View style={s.inputBox}>
              <TextInput
                style={s.input}
                placeholder="Пароль"
                placeholderTextColor={C.muted}
                secureTextEntry={hidden}
              />
              <Pressable hitSlop={10} onPress={() => setHidden(!hidden)} accessibilityRole="button">
                {hidden ? (
                  <SvgIcons.EyeHideIcon width={22} height={22} color={C.muted} />
                ) : (
                  <SvgIcons.EyeShowIcon width={22} height={22} color={C.muted} />
                )}
              </Pressable>
            </View>

            <Pressable
              style={({ pressed }) => [s.primaryButton, pressed && s.pressed]}
              onPress={onEnter}
              accessibilityRole="button"
            >
              <Text style={s.primaryButtonText}>Войти</Text>
            </Pressable>

            <View style={s.loginLinks}>
              <Text style={[s.link, s.center]}>Забыли логин или пароль?</Text>
              <Text style={[s.link, s.center]}>Резервирование счета</Text>
            </View>

            <Pressable style={({ pressed }) => [s.secondaryButton, pressed && s.pressed]}>
              <Text style={s.link}>Стать клиентом</Text>
            </Pressable>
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
  openOrg,
  openDocs,
  openCreate,
}: {
  orgShort: string;
  isIp: boolean;
  openOrg: () => void;
  openDocs: () => void;
  openCreate: () => void;
}) {
  const insets = useSafeAreaInsets();
  const pagerRef = useRef<ComponentRef<typeof ScrollView>>(null);
  const [pagerWidth, setPagerWidth] = useState(400);
  const [page, setPage] = useState(0);
  const [filter, setFilter] = useState('Все');
  const activeAccount = ACCOUNTS[page] ?? ACCOUNTS[0];
  const CardBg = activeAccount.Bg;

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
          {ACCOUNTS.map((a) => (
            <View key={a.id} style={[s.account, { width: pagerWidth }]}>
              <Text style={s.accountTitle}>Текущий (расчетный) счет</Text>
              <Text style={s.accountSub}>{a.name}</Text>
              <View style={s.accountNumRow}>
                <Text style={s.accountNumber}>{a.number}</Text>
                <SvgIcons.CopyIcon width={14} height={14} color={C.muted} />
              </View>
              <Text style={s.balance}>
                {a.sum} <Text style={s.currency}>{a.cur}</Text>
              </Text>
              <View style={s.actions}>
                <Pressable style={({ pressed }) => [s.actionTile, pressed && s.pressed]}>
                  <SvgIcons.ShareIcon width={22} height={22} color={C.text} />
                  <Text style={s.actionText}>Реквизиты</Text>
                </Pressable>
                <Pressable style={({ pressed }) => [s.actionTile, pressed && s.pressed]}>
                  <SvgIcons.ReferenceIcon width={22} height={22} color={C.text} />
                  <Text style={s.actionText}>Выписка</Text>
                </Pressable>
              </View>
            </View>
          ))}
        </ScrollView>

        <View style={s.dotsWrap}>
          <View style={s.dotsPill}>
            {ACCOUNTS.map((a, i) => (
              <Pressable
                key={a.id}
                onPress={() => {
                  setPage(i);
                  pagerRef.current?.scrollTo({ x: i * pagerWidth, animated: true });
                }}
                accessibilityRole="button"
                accessibilityLabel={`Счет ${a.cur}`}
                style={[s.dot, i === page && s.dotActive]}
              />
            ))}
          </View>
        </View>
      </View>

      <View style={s.quickRow}>
        <Pressable style={({ pressed }) => [s.quick, pressed && s.pressed]} onPress={openDocs}>
          <SvgIcons.ToSignIcon width={30} height={30} />
          <View style={s.flex}>
            <Text style={s.quickTitle}>На подпись</Text>
            <Text style={s.muted}>Новых: 535</Text>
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
function DocsTab() {
  const insets = useSafeAreaInsets();
  const [filter, setFilter] = useState('Все');
  const list = DOCS.filter((d) => filter === 'Все' || d.filterKey === filter);

  return (
    <View style={s.flex}>
      <ScrollView
        contentContainerStyle={[s.scrollBottom, { paddingTop: Math.max(insets.top, 14) }]}
        showsVerticalScrollIndicator={false}
      >
        <View style={s.topTitleRow}>
          <Text style={s.screenTitle}>Статусы документов</Text>
          <View style={s.topRightAction}>
            <SvgIcons.FilterIcon width={22} height={22} color={C.primary} />
          </View>
        </View>

        <View style={s.chipsRow}>
          {['Все', 'Исполненные', 'На подпись'].map((chip) => {
            const active = filter === chip;
            return (
              <Pressable
                key={chip}
                style={[s.chip, active && s.chipActive]}
                onPress={() => setFilter(chip)}
                accessibilityRole="button"
              >
                <Text style={[s.chipText, active && s.chipTextActive]}>{chip}</Text>
              </Pressable>
            );
          })}
        </View>

        <View style={s.datePillWrap}>
          <View style={s.datePill}>
            <Text style={s.datePillText}>01.12.2026</Text>
          </View>
        </View>

        {list.map((d) => (
          <View key={d.id} style={s.card}>
            <View style={s.statusRow}>
              <View style={[s.statusDot, { backgroundColor: d.color }]} />
              <Text style={[s.statusText, { color: d.color }]}>{d.status}</Text>
            </View>
            <Text style={s.docSum}>
              {d.sum}
              {!!d.cur && <Text style={s.docSumCur}> {d.cur}</Text>}
            </Text>
            <Text style={s.docTitle}>{d.title}</Text>
            {!!d.sub && <Text style={[s.muted, { marginTop: 4 }]}>{d.sub}</Text>}
          </View>
        ))}
      </ScrollView>

      <Pressable style={({ pressed }) => [s.fab, pressed && s.pressed]} accessibilityLabel="Избранное">
        <SvgIcons.StarDefaultIcon width={24} height={24} color={C.primary} />
      </Pressable>
    </View>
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
function ProductsTab() {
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
          <Pressable style={({ pressed }) => [s.serviceCard, pressed && s.pressed]}>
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
  const [logged, setLogged] = useState(false);
  const [tab, setTab] = useState<Tab>('home');
  const [orgIndex, setOrgIndex] = useState(0);
  const [orgOpen, setOrgOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);

  const activeOrg = ORGS[orgIndex] ?? ORGS[0];

  return (
    <View style={s.webRoot}>
      <View style={s.appFrame}>
        {!logged ? (
          <LoginScreen
            onEnter={() => {
              setTab('home');
              setLogged(true);
            }}
          />
        ) : (
          <View style={s.screen}>
            <AmbientBackground />
            <View style={s.flex}>
              {tab === 'home' && (
                <HomeTab
                  orgShort={activeOrg.short}
                  isIp={activeOrg.isIp}
                  openOrg={() => setOrgOpen(true)}
                  openDocs={() => setTab('docs')}
                  openCreate={() => setTab('create')}
                />
              )}
              {tab === 'docs' && <DocsTab />}
              {tab === 'create' && <CreateTab />}
              {tab === 'products' && <ProductsTab />}
              {tab === 'info' && (
                <InfoTab
                  orgName={activeOrg.name}
                  isIp={activeOrg.isIp}
                  openOrg={() => setOrgOpen(true)}
                  logout={() => setLogged(false)}
                  openChat={() => setChatOpen(true)}
                />
              )}

              {tab === 'home' && (
                <Pressable
                  style={({ pressed }) => [s.fab, pressed && s.pressed]}
                  onPress={() => setChatOpen(true)}
                  accessibilityRole="button"
                  accessibilityLabel="Открыть чат"
                >
                  <SvgIcons.ChatFabIcon width={24} height={24} color={C.primary} />
                </Pressable>
              )}
            </View>

            <MainBottomBar active={tab} onPress={setTab} />

            {/* Выбор организации (скриншот 13.18.37) */}
            <Modal
              visible={orgOpen}
              transparent
              animationType="slide"
              onRequestClose={() => setOrgOpen(false)}
            >
              <Pressable style={s.overlay} onPress={() => setOrgOpen(false)}>
                <View style={[s.sheet, { paddingBottom: insets.bottom + 24 }]}>
                  <View style={s.handle} />
                  <Text style={s.sheetTitle}>Выберите организацию</Text>
                  {ORGS.map((item, idx) => (
                    <Pressable
                      key={item.id}
                      style={({ pressed }) => [s.orgOptionRow, pressed && s.pressed]}
                      onPress={() => {
                        setOrgIndex(idx);
                        setOrgOpen(false);
                      }}
                      accessibilityRole="button"
                    >
                      <OrgAvatar isIp={item.isIp} size={34} />
                      <Text style={s.orgOptionText}>{item.name}</Text>
                      {idx === orgIndex && <SvgIcons.CheckMarkIcon width={22} height={22} />}
                    </Pressable>
                  ))}
                </View>
              </Pressable>
            </Modal>

            {/* Чат с ИИ-ассистентом */}
            <Modal
              visible={chatOpen}
              animationType="slide"
              onRequestClose={() => setChatOpen(false)}
            >
              <View style={s.webRoot}>
                <View style={s.appFrame}>
                  <View style={[s.chatHeader, { paddingTop: Math.max(insets.top, 12) }]}>
                    <View style={s.orgRow}>
                      <Pressable
                        style={s.chatBackBtn}
                        onPress={() => setChatOpen(false)}
                        accessibilityRole="button"
                        accessibilityLabel="Закрыть чат"
                      >
                        <SvgIcons.LeftArrowIcon width={22} height={22} color={C.white} />
                      </Pressable>
                      <View style={s.flex}>
                        <Text style={s.chatHeaderTitle}>Платёжный ассистент</Text>
                        <Text style={s.chatHeaderSub}>СберБизнес · Платёж с проверкой</Text>
                      </View>
                    </View>
                  </View>
                  <View style={s.empty}>
                    <SvgIcons.AiStarsIcon width={64} height={64} />
                    <Text style={s.emptyTitle}>Чат с ассистентом скоро появится</Text>
                    <Text style={[s.muted, s.center]}>
                      Здесь будет повтор платежей, сверка реквизитов и прогноз остатка
                    </Text>
                  </View>
                </View>
              </View>
            </Modal>
          </View>
        )}
      </View>
    </View>
  );
}

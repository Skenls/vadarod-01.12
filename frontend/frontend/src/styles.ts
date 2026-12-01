import { Platform, StyleSheet } from 'react-native';
import { palette } from './theme/apkTokens';
import { Fonts } from './theme/fonts';

export const C = {
  primary: palette.colorPrimary, // #107f8c
  primaryAccent: palette.malachite_03, // #21a19a
  primaryDark: palette.malachite_01, // #005e7f
  soft: palette.malachite_06, // #dbe8ec
  mintSoft: palette.malachite_04, // #90d0cc
  bg: '#eef3ff',
  surfaceMuted: palette.asphalt_05, // #f2f4f7
  white: palette.white, // #ffffff
  text: palette.graphite_01, // #1f1f22
  textSecondary: palette.graphite_02, // #565b62
  muted: palette.asphalt_01, // #7d838a
  hint: palette.asphalt_02, // #b2b8bf
  border: palette.border, // #d0d7dd
  divider: palette.mystic, // #dce0ec
  warning: palette.pumpkin_02, // #ff9900
  badgeNew: '#3688f8',
  success: palette.meadow_green, // #11bf6a
  error: palette.ruby_03, // #db1237
  bottomBarBg: palette.graphite_01, // #1f1f22
  bottomBarInactive: '#a4aab2',
  outerWebBg: '#e4eaf2',
};

const cardShadow = Platform.select({
  web: { boxShadow: '0 4px 18px rgba(16, 40, 60, 0.06)' },
  default: {
    elevation: 2,
    shadowColor: '#10283c',
    shadowOpacity: 0.06,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: 4 },
  },
});

const fabShadow = Platform.select({
  web: { boxShadow: '0 6px 20px rgba(16, 40, 60, 0.14)' },
  default: {
    elevation: 5,
    shadowColor: '#10283c',
    shadowOpacity: 0.14,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: 4 },
  },
});

export const styles = StyleSheet.create({
  webRoot: {
    flex: 1,
    backgroundColor: Platform.OS === 'web' ? C.outerWebBg : C.bg,
    alignItems: 'center',
  },
  appFrame: {
    flex: 1,
    width: '100%',
    maxWidth: 440,
    backgroundColor: C.bg,
    overflow: 'hidden',
  },
  flex: { flex: 1 },
  grow: { flexGrow: 1 },
  screen: { flex: 1, backgroundColor: C.bg },
  loginScreen: { flex: 1, backgroundColor: C.white },
  center: { textAlign: 'center' },
  pressed: { opacity: 0.72 },
  scrollBottom: { paddingBottom: 100 },
  muted: {
    fontFamily: Fonts.textRegular,
    color: C.muted,
    fontSize: 13,
    lineHeight: 18,
  },
  link: {
    fontFamily: Fonts.textMedium,
    color: C.primary,
    fontSize: 16,
  },

  // Ambient gradient blobs behind authenticated screens (bg_after_auth_front.xml)
  ambientWrap: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: '#eef3ff',
    overflow: 'hidden',
    pointerEvents: 'none',
  },
  blobLeftPink: {
    position: 'absolute',
    width: 340,
    height: 340,
    borderRadius: 170,
    backgroundColor: 'rgba(236, 178, 224, 0.48)',
    top: 280,
    left: -150,
    ...(Platform.OS === 'web' ? { filter: 'blur(64px)' } : {}),
  },
  blobRightCyan: {
    position: 'absolute',
    width: 360,
    height: 360,
    borderRadius: 180,
    backgroundColor: 'rgba(35, 232, 220, 0.30)',
    top: 230,
    right: -150,
    ...(Platform.OS === 'web' ? { filter: 'blur(64px)' } : {}),
  },
  blobTopMint: {
    position: 'absolute',
    width: 260,
    height: 260,
    borderRadius: 130,
    backgroundColor: 'rgba(82, 238, 98, 0.22)',
    top: -40,
    right: -70,
    ...(Platform.OS === 'web' ? { filter: 'blur(60px)' } : {}),
  },

  // Вход (screenshot 13.18.22)
  loginTopBar: {
    paddingHorizontal: 20,
    paddingBottom: 10,
    flexDirection: 'row',
    alignItems: 'center',
  },
  demoLink: {
    fontFamily: Fonts.textMedium,
    color: C.primary,
    fontSize: 17,
  },
  logoBox: {
    alignItems: 'center',
    justifyContent: 'center',
    paddingTop: 28,
    paddingBottom: 34,
  },
  loginContent: {
    flexGrow: 1,
    paddingHorizontal: 18,
    gap: 16,
    paddingBottom: 22,
  },
  inputBox: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    backgroundColor: C.white,
    borderWidth: 1,
    borderColor: C.border,
    borderRadius: 16,
    paddingHorizontal: 16,
    height: 54,
  },
  input: {
    flex: 1,
    fontFamily: Fonts.textRegular,
    fontSize: 16,
    color: C.text,
    height: '100%',
  },
  primaryButton: {
    backgroundColor: C.primary,
    borderRadius: 28,
    height: 52,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 8,
  },
  primaryButtonText: {
    fontFamily: Fonts.textMedium,
    color: C.white,
    fontSize: 16,
  },
  loginLinks: {
    alignItems: 'center',
    gap: 24,
    marginTop: 12,
  },
  secondaryButton: {
    backgroundColor: C.surfaceMuted,
    borderRadius: 28,
    height: 52,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 'auto',
  },

  // Нижнее меню (screenshots 13.18.22–13.18.42)
  bottomBar: {
    flexDirection: 'row',
    backgroundColor: C.bottomBarBg,
    borderTopLeftRadius: 20,
    borderTopRightRadius: 20,
    paddingTop: 6,
    paddingHorizontal: 6,
    alignItems: 'center',
  },
  loginBarItem: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    height: 58,
  },
  barItem: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 4,
    paddingVertical: 4,
  },
  barPlusBox: {
    width: 24,
    height: 24,
    borderRadius: 7,
    alignItems: 'center',
    justifyContent: 'center',
  },
  barLabel: {
    fontFamily: Fonts.textMedium,
    fontSize: 11,
    color: C.bottomBarInactive,
  },
  barLabelActive: {
    color: C.primaryAccent,
  },

  // Заголовок экранов (Документы, Создать, Продукты)
  topTitleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 16,
    paddingBottom: 14,
    position: 'relative',
  },
  screenTitle: {
    fontFamily: Fonts.displaySemiBold,
    color: C.text,
    fontSize: 18,
    textAlign: 'center',
  },
  topRightAction: {
    position: 'absolute',
    right: 16,
    bottom: 12,
    width: 36,
    height: 36,
    alignItems: 'center',
    justifyContent: 'center',
  },

  // Шапка главной и инфо (организация)
  orgRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingHorizontal: 16,
  },
  orgButton: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  orgName: {
    fontFamily: Fonts.textMedium,
    color: C.text,
    fontSize: 15,
    flexShrink: 1,
  },
  circleIconBtn: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: 'rgba(255,255,255,0.82)',
    alignItems: 'center',
    justifyContent: 'center',
  },

  // Главная — hero блок счетов (screenshots 13.18.24, 13.18.39)
  heroCard: {
    paddingBottom: 22,
    overflow: 'hidden',
    backgroundColor: 'rgba(255,255,255,0.65)',
  },
  pager: { marginTop: 14 },
  account: {
    alignItems: 'center',
    paddingHorizontal: 20,
  },
  accountTitle: {
    fontFamily: Fonts.textRegular,
    color: C.text,
    fontSize: 15,
    textAlign: 'center',
  },
  accountSub: {
    fontFamily: Fonts.textRegular,
    color: C.text,
    fontSize: 15,
    marginTop: 2,
    textAlign: 'center',
  },
  accountNumRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    marginTop: 6,
  },
  accountNumber: {
    fontFamily: Fonts.textRegular,
    color: C.textSecondary,
    fontSize: 13,
    letterSpacing: 0.2,
  },
  balance: {
    fontFamily: Fonts.displaySemiBold,
    color: C.text,
    fontSize: 34,
    marginTop: 14,
  },
  currency: {
    fontFamily: Fonts.textRegular,
    color: C.textSecondary,
    fontSize: 18,
  },
  actions: {
    flexDirection: 'row',
    justifyContent: 'center',
    gap: 12,
    marginTop: 18,
  },
  actionTile: {
    width: 106,
    height: 76,
    borderRadius: 18,
    backgroundColor: 'rgba(255,255,255,0.78)',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.9)',
  },
  actionText: {
    fontFamily: Fonts.textMedium,
    color: C.text,
    fontSize: 13,
  },
  dotsWrap: {
    alignItems: 'center',
    marginTop: 22,
  },
  dotsPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    backgroundColor: 'rgba(255,255,255,0.88)',
    borderRadius: 14,
    paddingHorizontal: 10,
    paddingVertical: 6,
  },
  dot: {
    width: 6,
    height: 6,
    borderRadius: 3,
    backgroundColor: C.hint,
  },
  dotActive: {
    width: 14,
    height: 6,
    borderRadius: 3,
    backgroundColor: C.text,
  },

  // Быстрые кнопки и 3D-баннеры
  quickRow: {
    flexDirection: 'row',
    gap: 12,
    paddingHorizontal: 14,
    marginTop: 14,
  },
  quick: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    backgroundColor: C.white,
    borderRadius: 20,
    paddingHorizontal: 14,
    paddingVertical: 14,
    ...cardShadow,
  },
  quickTitle: {
    fontFamily: Fonts.textMedium,
    color: C.text,
    fontSize: 15,
  },
  banners: {
    paddingHorizontal: 14,
    paddingVertical: 14,
    gap: 10,
  },
  banner: {
    width: 128,
    height: 128,
    borderRadius: 20,
    overflow: 'hidden',
    padding: 12,
    justifyContent: 'space-between',
    backgroundColor: C.primaryDark,
    ...cardShadow,
  },
  bannerText: {
    fontFamily: Fonts.textMedium,
    color: C.white,
    fontSize: 13,
    lineHeight: 16,
    zIndex: 2,
  },
  bannerImg: {
    position: 'absolute',
    right: 4,
    bottom: 2,
    width: 72,
    height: 72,
  },

  // Карточки и списки
  card: {
    backgroundColor: C.white,
    borderRadius: 22,
    marginHorizontal: 14,
    marginBottom: 12,
    padding: 16,
    ...cardShadow,
  },
  sectionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  sectionHeaderLeft: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  sectionOverline: {
    fontFamily: Fonts.textMedium,
    color: C.text,
    fontSize: 13,
    letterSpacing: 0.4,
    textTransform: 'uppercase',
  },
  sectionOverlineMuted: {
    fontFamily: Fonts.textMedium,
    color: C.textSecondary,
    fontSize: 13,
    letterSpacing: 0.4,
    textTransform: 'uppercase',
  },
  outsideSectionHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    marginHorizontal: 20,
    marginTop: 8,
    marginBottom: 12,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 14,
    paddingVertical: 11,
  },
  rowDivider: {
    borderBottomWidth: 1,
    borderBottomColor: C.surfaceMuted,
  },
  rowTitle: {
    fontFamily: Fonts.textRegular,
    color: C.text,
    fontSize: 16,
  },
  docTitle: {
    fontFamily: Fonts.textMedium,
    color: C.text,
    fontSize: 14,
    lineHeight: 19,
    textTransform: 'uppercase',
  },
  statusRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  statusDot: {
    width: 7,
    height: 7,
    borderRadius: 3.5,
  },
  statusText: {
    fontFamily: Fonts.textRegular,
    fontSize: 14,
  },
  docSum: {
    fontFamily: Fonts.displaySemiBold,
    color: C.text,
    fontSize: 22,
    marginTop: 8,
    marginBottom: 6,
  },
  docSumCur: {
    fontFamily: Fonts.textRegular,
    color: C.textSecondary,
    fontSize: 14,
  },

  // Сегментированный переключатель и чипы фильтров
  segments: {
    flexDirection: 'row',
    backgroundColor: C.surfaceMuted,
    borderRadius: 20,
    padding: 3,
    marginTop: 14,
    marginBottom: 8,
  },
  segmentsOuter: {
    flexDirection: 'row',
    backgroundColor: 'rgba(255,255,255,0.68)',
    borderRadius: 22,
    padding: 3,
    marginHorizontal: 14,
    marginBottom: 14,
  },
  segment: {
    flex: 1,
    paddingVertical: 9,
    borderRadius: 18,
    alignItems: 'center',
    justifyContent: 'center',
  },
  segmentActive: {
    backgroundColor: C.white,
    ...cardShadow,
  },
  segmentText: {
    fontFamily: Fonts.textMedium,
    color: C.muted,
    fontSize: 14,
  },
  segmentTextActive: {
    color: C.text,
  },
  chipsRow: {
    flexDirection: 'row',
    gap: 8,
    paddingHorizontal: 14,
    marginBottom: 12,
  },
  chip: {
    backgroundColor: C.white,
    borderRadius: 20,
    paddingHorizontal: 16,
    paddingVertical: 8,
    ...cardShadow,
  },
  chipActive: {
    backgroundColor: C.text,
  },
  chipText: {
    fontFamily: Fonts.textMedium,
    fontSize: 14,
    color: C.text,
  },
  chipTextActive: {
    color: C.white,
  },
  datePillWrap: {
    alignItems: 'center',
    marginBottom: 12,
  },
  datePill: {
    backgroundColor: C.white,
    borderRadius: 16,
    paddingHorizontal: 14,
    paddingVertical: 6,
    ...cardShadow,
  },
  datePillText: {
    fontFamily: Fonts.textRegular,
    color: C.text,
    fontSize: 13,
  },

  // Продукты и сервисы (screenshots 13.18.34, 13.18.40)
  grid2: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    rowGap: 10,
    marginTop: 14,
  },
  tile2: {
    width: '48.5%',
    height: 102,
    backgroundColor: C.surfaceMuted,
    borderRadius: 16,
    padding: 12,
    overflow: 'hidden',
  },
  grid3: {
    flexDirection: 'row',
    gap: 8,
    marginTop: 14,
  },
  tile3: {
    flex: 1,
    height: 118,
    backgroundColor: C.surfaceMuted,
    borderRadius: 16,
    padding: 10,
    overflow: 'hidden',
  },
  tileTitle: {
    fontFamily: Fonts.textRegular,
    color: C.text,
    fontSize: 14,
    lineHeight: 18,
    zIndex: 2,
  },
  tileImg2: {
    position: 'absolute',
    right: 4,
    bottom: -4,
    width: 82,
    height: 82,
  },
  tileImg3: {
    position: 'absolute',
    right: 2,
    bottom: -4,
    width: 70,
    height: 70,
  },
  serviceCardWrap: {
    marginHorizontal: 14,
    marginBottom: 14,
    position: 'relative',
  },
  serviceCard: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 14,
    backgroundColor: C.white,
    borderRadius: 20,
    padding: 14,
    ...cardShadow,
  },
  serviceImg: {
    width: 72,
    height: 72,
    borderRadius: 16,
    backgroundColor: C.surfaceMuted,
  },
  serviceTitle: {
    fontFamily: Fonts.textMedium,
    color: C.text,
    fontSize: 16,
    marginBottom: 4,
  },
  badgePill: {
    position: 'absolute',
    top: -10,
    right: 12,
    borderRadius: 12,
    paddingHorizontal: 12,
    paddingVertical: 4,
    zIndex: 3,
  },
  badgeText: {
    fontFamily: Fonts.textMedium,
    color: C.white,
    fontSize: 12,
  },

  // Инфо (screenshot 13.18.42)
  promo: {
    alignItems: 'center',
    gap: 6,
    marginHorizontal: 14,
    marginTop: 14,
    marginBottom: 14,
    paddingVertical: 20,
    paddingHorizontal: 16,
    borderRadius: 20,
    overflow: 'hidden',
    ...cardShadow,
  },
  promoIconsRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    marginBottom: 4,
  },
  promoEmojiIcon: {
    width: 24,
    height: 24,
  },
  promoTitle: {
    fontFamily: Fonts.displaySemiBold,
    color: C.white,
    fontSize: 20,
    textAlign: 'center',
  },
  promoSub: {
    fontFamily: Fonts.textRegular,
    color: 'rgba(255,255,255,0.82)',
    fontSize: 14,
    textAlign: 'center',
  },

  // Пустые состояния, FAB, чат, шторка выбора организации
  empty: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 12,
    padding: 24,
  },
  emptyBlock: {
    alignItems: 'center',
    paddingVertical: 22,
    gap: 10,
  },
  emptyFolderImg: {
    width: 146,
    height: 146,
  },
  emptyTitle: {
    fontFamily: Fonts.textMedium,
    color: C.text,
    fontSize: 18,
  },
  fab: {
    position: 'absolute',
    right: 16,
    bottom: 16,
    width: 56,
    height: 56,
    borderRadius: 28,
    backgroundColor: C.white,
    alignItems: 'center',
    justifyContent: 'center',
    ...fabShadow,
  },
  overlay: {
    flex: 1,
    backgroundColor: 'rgba(20, 30, 38, 0.42)',
    justifyContent: 'flex-end',
    alignItems: 'center',
  },
  sheet: {
    width: '100%',
    maxWidth: 440,
    backgroundColor: C.white,
    borderTopLeftRadius: 26,
    borderTopRightRadius: 26,
    paddingHorizontal: 20,
    paddingTop: 12,
    gap: 6,
  },
  handle: {
    alignSelf: 'center',
    width: 44,
    height: 4,
    borderRadius: 2,
    backgroundColor: C.border,
    marginBottom: 10,
  },
  sheetTitle: {
    fontFamily: Fonts.displaySemiBold,
    color: C.text,
    fontSize: 20,
    marginBottom: 8,
  },
  orgOptionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingVertical: 12,
  },
  orgOptionText: {
    flex: 1,
    fontFamily: Fonts.textRegular,
    color: C.text,
    fontSize: 15,
    lineHeight: 20,
  },
  orgIpBadge: {
    width: 34,
    height: 34,
    borderRadius: 17,
    backgroundColor: '#f7edf1',
    alignItems: 'center',
    justifyContent: 'center',
  },
  orgIpBadgeText: {
    fontFamily: Fonts.displayBold,
    color: '#9c1444',
    fontSize: 18,
  },
  chatHeader: {
    backgroundColor: C.primary,
    paddingBottom: 16,
    borderBottomLeftRadius: 24,
    borderBottomRightRadius: 24,
  },
  chatHeaderTitle: {
    fontFamily: Fonts.displaySemiBold,
    color: C.white,
    fontSize: 18,
  },
  chatHeaderSub: {
    fontFamily: Fonts.textRegular,
    color: 'rgba(255,255,255,0.8)',
    fontSize: 12,
  },
  chatBackBtn: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: 'rgba(255,255,255,0.18)',
    alignItems: 'center',
    justifyContent: 'center',
  },
});

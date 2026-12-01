/**
 * Design tokens & React Native theme extracted from unpacked SberBusiness Android APK.
 * Sources:
 * - apk/unpacked/res/values/colors.xml
 * - apk/unpacked/res/values/dimens.xml
 * - apk/unpacked/res/values/styles.xml
 * - apk/unpacked/res/values-night/styles.xml
 * - apk/unpacked/res/font/gilroy.xml
 *
 * Note: values-night/colors.xml is not present in the APK; dark palette is derived
 * from brand/Material dark equivalents for React Native dark mode support.
 */

export const palette = {
  "asphalt": "#7d838a",
  "asphalt01": "#7d838a",
  "asphalt02": "#b2b8bf",
  "asphalt03": "#d0d7dd",
  "asphalt04": "#e4e8eb",
  "asphalt05": "#f2f4f7",
  "asphalt06": "#dcdcdc",
  "asphalt_01": "#7d838a",
  "asphalt_02": "#dcdcdc",
  "asphalt_03": "#d0d7dd",
  "asphalt_04": "#e4e8eb",
  "asphalt_05": "#f2f4f7",
  "asphalt_five": "#f2f4f7",
  "asphalt_four": "#e4e8eb",
  "asphalt_three": "#d0d7dd",
  "asphalt_two": "#b2b8bf",
  "background_button_solid_green": "#21a19a",
  "background_error": "#f54336",
  "background_item": "#ffffff",
  "background_separator": "#dce0ec",
  "background_tab_button_green": "#21a19a",
  "black_80pc": "#cd000000",
  "blackalhpa": "#de000000",
  "blue_for_signature": "#198cfe",
  "border": "#d0d7dd",
  "byn_gradient0": "#ffffffff",
  "byn_gradient1": "#00ffffff",
  "calendar_selected_day_bg": "#005e7f",
  "calendar_selected_range_bg": "#f2f4f7",
  "call_notification_answer_color": "#1d873b",
  "call_notification_decline_color": "#d93025",
  "chooser_background": "#ffffff",
  "chrome_grey": "#f2f2f2",
  "clustering_0": "#005e7f",
  "clustering_1": "#107f8c",
  "clustering_2": "#21a19a",
  "colorAccent": "#21a19a",
  "colorAccentDark": "#21a19a",
  "colorAccentRedesigne": "#107f8c",
  "colorBackgroundButton": "#dbe8ec",
  "colorBlackAlpha10": "#1a000000",
  "colorBlackAlpha139": "#8b000000",
  "colorBlackAlpha30": "#1e000000",
  "colorBlackAlpha54": "#8c000000",
  "colorBlackAlpha70": "#b3000000",
  "colorBlackMain": "#de000000",
  "colorContent": "#ffffff",
  "colorGray10": "#8b000000",
  "colorGray20": "#e2e6e7",
  "colorGray30": "#6d6d6d",
  "colorGreen21": "#21a138",
  "colorGreen43": "#43a335",
  "colorGreen78": "#00bc78",
  "colorGrey4": "#d2d2d2",
  "colorOrangeText": "#ff9700",
  "colorPrimary": "#107f8c",
  "colorPrimaryButton": "#107f8c",
  "colorPrimaryDark": "#21a19a",
  "colorPrimaryTextButton": "#ffffff",
  "colorRed5": "#d50000",
  "colorRegistrationTopPanel": "#fafafa",
  "colorSecondaryButton": "#f2f4f7",
  "colorSecondaryTextButton": "#005e7f",
  "colorTabSelect": "#566266",
  "colorTransparent": "#00000000",
  "colorWhiteMain": "#fafafa",
  "color_date_statement_alfa_15": "#26ebebf5",
  "contractor_background": "#f9fafb",
  "controlNormal": "#c5c5c5",
  "currencies_green": "#11bf6a",
  "currencies_red": "#ff3900",
  "currency_alpha_60": "#99107f8c",
  "currency_graphite_alpha_50": "#801f1f22",
  "currency_white_alpha_50": "#80ffffff",
  "dateTimeRangePickerStateNonSelectable": "#1f1f22",
  "emerald_green": "#21a19a",
  "emerald_green_dark": "#21a19a",
  "fast_scroller_bar": "#42000000",
  "fast_scroller_handle_idle": "#ff737373",
  "filter_select": "#e4e8eb",
  "graphite": "#1f1f22",
  "graphite01": "#1f1f22",
  "graphite_01": "#1f1f22",
  "graphite_01_alpha_70": "#b31f1f22",
  "graphite_02": "#565b62",
  "graphite_two": "#565b62",
  "grey_100": "#f5f5f5",
  "grey_200": "#eeeeee",
  "grey_500": "#9e9e9e",
  "grey_600": "#757575",
  "grey_700": "#616161",
  "indicator_green": "#90d0cc",
  "iron_gray": "#dddfe1",
  "main_green": "#107f8c",
  "malachite01": "#005e7f",
  "malachite02": "#107f8c",
  "malachite_01": "#005e7f",
  "malachite_02": "#107f8c",
  "malachite_03": "#21a19a",
  "malachite_04": "#90d0cc",
  "malachite_05": "#bef8ec",
  "malachite_06": "#dbe8ec",
  "malachite_four": "#90d0cc",
  "malachite_one": "#005e7f",
  "malachite_ripple": "#1f107f8c",
  "malachite_three": "#21a19a",
  "malachite_two": "#107f8c",
  "meadow_green": "#11bf6a",
  "mirage_gray": "#1b2733",
  "mirage_gray_50pc": "#801b2733",
  "mirage_gray_70pc": "#b31b2733",
  "mystic": "#dce0ec",
  "mystic_20pc": "#33dce0ec",
  "mystic_80pc": "#cddce0ec",
  "orange_tree_poppy": "#ff9900",
  "porcelain": "#f3f4f5",
  "pumpkin_01": "#e58a00",
  "pumpkin_02": "#ff9900",
  "pumpkin_03": "#ffb13b",
  "pumpkin_04": "#ffd9a0",
  "pumpkin_05": "#fff5e6",
  "pumpkin_two": "#ff9900",
  "readonly_background": "#f2f4f7",
  "red_pomegranate": "#f54336",
  "refused": "#db1237",
  "ruby_01": "#a80e2a",
  "ruby_02": "#c11030",
  "ruby_03": "#db1237",
  "ruby_04": "#ffbdc5",
  "ruby_05": "#ffe5e8",
  "ruby_special": "#e75872",
  "secondary_text": "#727272",
  "shuttle_gray": "#5f697b",
  "silver": "#c5c5c5",
  "silver_sand": "#babec1",
  "skeleton": "#dddfe1",
  "sky_01": "#0f5498",
  "sky_02": "#1358bf",
  "sky_02_alpha_50": "#801358bf",
  "sky_03": "#198cfe",
  "sky_04": "#93b7ed",
  "sky_05": "#f2f8ff",
  "snowy": "#ffffff",
  "standart_sky": "#1358bf",
  "standart_sky_02": "#1358bf",
  "status_import": "#a80e2a",
  "status_refused": "#a80e2a",
  "steel_blue": "#5c8ac1",
  "sunny_01": "#ffd645",
  "switchOff": "#b2b8bf",
  "switchOn": "#107f8c",
  "text_black_russian_50pc": "#8000041b",
  "text_black_russian_90pc": "#e600041b",
  "text_emerald_green": "#21a19a",
  "text_mirage_gray": "#1b2733",
  "text_mirage_gray_50pc": "#801b2733",
  "text_mirage_gray_90pc": "#e61b2733",
  "text_steel_blue": "#5c8ac1",
  "text_white": "#ffffff",
  "trans_black_25": "#40000000",
  "white": "#ffffff",
  "white_50pc": "#80ffffff",
  "white_alpha_15": "#26ffffff",
  "white_alpha_50": "#80ffffff",
  "white_alpha_65": "#a6ffffff"
} as const;

export interface ThemeColors {
  primary: string;
  primaryDark: string;
  accent: string;
  accentRedesigned: string;
  background: string;
  surface: string;
  surfaceSecondary: string;
  surfaceReadOnly: string;
  surfaceContractor: string;
  textPrimary: string;
  textSecondary: string;
  textHint: string;
  border: string;
  divider: string;
  error: string;
  errorSurface: string;
  warning: string;
  warningSurface: string;
  success: string;
  info: string;
  infoSurface: string;
}

export const lightColors: ThemeColors = {
  "primary": "#107f8c",
  "primaryDark": "#21a19a",
  "accent": "#107f8c",
  "accentRedesigned": "#107f8c",
  "background": "#ffffff",
  "surface": "#ffffff",
  "surfaceSecondary": "#f2f4f7",
  "surfaceReadOnly": "#f2f4f7",
  "surfaceContractor": "#f9fafb",
  "textPrimary": "#1f1f22",
  "textSecondary": "#7d838a",
  "textHint": "#b2b8bf",
  "border": "#d0d7dd",
  "divider": "#dce0ec",
  "error": "#db1237",
  "errorSurface": "#ffe5e8",
  "warning": "#ff9900",
  "warningSurface": "#fff5e6",
  "success": "#11bf6a",
  "info": "#1358bf",
  "infoSurface": "#f2f8ff"
};

export const darkColors: ThemeColors = {
  "primary": "#21a19a",
  "primaryDark": "#005e7f",
  "accent": "#21a19a",
  "accentRedesigned": "#21a19a",
  "background": "#121212",
  "surface": "#1f1f22",
  "surfaceSecondary": "#2a2b2f",
  "surfaceReadOnly": "#242529",
  "surfaceContractor": "#1a1b1e",
  "textPrimary": "#ffffff",
  "textSecondary": "#b2b8bf",
  "textHint": "#7d838a",
  "border": "#565b62",
  "divider": "#2e3136",
  "error": "#e75872",
  "errorSurface": "#3a161c",
  "warning": "#ffb13b",
  "warningSurface": "#33240d",
  "success": "#11bf6a",
  "info": "#198cfe",
  "infoSurface": "#13263a"
};

export const fontFamilies = {
  "gilroy": [
    {
      "font": "@font/gilroy_light",
      "weight": 200,
      "style": "normal"
    },
    {
      "font": "@font/gilroy_regular",
      "weight": 400,
      "style": "normal"
    },
    {
      "font": "@font/gilroy_medium",
      "weight": 500,
      "style": "normal"
    },
    {
      "font": "@font/gilroy_semi_bold",
      "weight": 600,
      "style": "normal"
    },
    {
      "font": "@font/gilroy_extra_bold",
      "weight": 800,
      "style": "italic"
    }
  ],
  "sbsans": [
    "sbsans_text",
    "sbsans_text_medium",
    "sbsans_text_semi_bold",
    "sbsans_display_semi_bold"
  ]
} as const;

export interface TextStyleToken {
  fontSize?: number;
  fontFamily?: string;
  letterSpacing?: number;
  fontStyle?: string;
  textTransform?: 'uppercase' | 'none';
}

export const typographyScale: Record<string, TextStyleToken> = {
  "textAppearance": {
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "body12": {
    "fontSize": 12,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "body12Medium": {
    "fontSize": 12,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "body14": {
    "fontSize": 14,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "body14Light": {
    "fontSize": 14,
    "fontFamily": "gilroy_light",
    "letterSpacing": -0.0225
  },
  "body14MediumB4": {
    "fontSize": 14,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "body14MediumBold": {
    "fontSize": 14,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225,
    "fontStyle": "bold"
  },
  "body14RegularB5": {
    "fontSize": 14,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "body15": {
    "fontSize": 15,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "body15Medium": {
    "fontSize": 15,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "body16": {
    "fontSize": 16,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "body16Light": {
    "fontSize": 16,
    "fontFamily": "gilroy_light",
    "letterSpacing": -0.0225
  },
  "body16MediumB2": {
    "fontSize": 16,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "body16Regular": {
    "fontSize": 16,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "body17": {
    "fontSize": 17,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "body17Header": {
    "fontSize": 17,
    "fontFamily": "sbsans_text_semi_bold",
    "letterSpacing": -0.0225
  },
  "body18": {
    "fontSize": 18,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "body18Header": {
    "fontSize": 18,
    "fontFamily": "sbsans_text_semi_bold",
    "letterSpacing": -0.0225
  },
  "body20": {
    "fontSize": 20,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "body20Header": {
    "fontSize": 18,
    "fontFamily": "sbsans_text_semi_bold",
    "letterSpacing": -0.0225
  },
  "body90Medium": {
    "fontSize": 100,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "button": {
    "fontSize": 16,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.00225,
    "fontStyle": "normal",
    "textTransform": "none"
  },
  "buttonDialog": {
    "fontSize": 14,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.00225,
    "fontStyle": "normal",
    "textTransform": "none"
  },
  "buttonOperations": {
    "fontSize": 15,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.00225,
    "fontStyle": "normal",
    "textTransform": "none"
  },
  "buttonGroup": {
    "fontSize": 13,
    "fontFamily": "sbsans_display_semi_bold",
    "letterSpacing": -0.00225,
    "fontStyle": "normal",
    "textTransform": "none"
  },
  "calendar": {
    "fontFamily": "sbsans_text"
  },
  "caption10": {
    "fontSize": 10,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "caption10MediumCaption2": {
    "fontSize": 10,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "caption11": {
    "fontSize": 11,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "caption11Medium": {
    "fontSize": 11,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "caption12": {
    "fontSize": 12,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "caption12MediumCaption1": {
    "fontSize": 12,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "caption12Regular": {
    "fontSize": 12,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "caption13": {
    "fontSize": 13,
    "fontFamily": "sbsans_text",
    "letterSpacing": 0.005
  },
  "caption13Medium": {
    "fontSize": 13,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": 0.005
  },
  "caption14": {
    "fontSize": 14,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "caption14Medium": {
    "fontSize": 14,
    "fontFamily": "gilroy_medium",
    "letterSpacing": -0.0225
  },
  "editHint": {
    "fontSize": 12,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "editTitle": {
    "fontSize": 12,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "header15": {
    "fontSize": 15,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "header15Medium": {
    "fontSize": 15,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "header16": {
    "fontSize": 16,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "header16Medium": {
    "fontSize": 16,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "header16Text": {
    "fontSize": 16,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "header17": {
    "fontSize": 17,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "header17Medium": {
    "fontSize": 17,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "header17SemiBold": {
    "fontSize": 17,
    "fontFamily": "gilroy_semi_bold",
    "letterSpacing": -0.0225
  },
  "header18": {
    "fontSize": 18,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "header18Medium": {
    "fontSize": 18,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "header18SemiBoldH4": {
    "fontSize": 18,
    "fontFamily": "gilroy_semi_bold",
    "letterSpacing": -0.0225
  },
  "header20": {
    "fontSize": 20,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "header20Medium": {
    "fontSize": 20,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "header20SemiBoldDisplay": {
    "fontSize": 20,
    "fontFamily": "sbsans_display_semi_bold",
    "letterSpacing": -0.0225
  },
  "header20SemiBoldH3": {
    "fontSize": 20,
    "fontFamily": "sbsans_display_semi_bold",
    "letterSpacing": -0.0225
  },
  "header20Semibold": {
    "fontSize": 20,
    "fontFamily": "sbsans_display_semi_bold",
    "letterSpacing": -0.0225
  },
  "header22": {
    "fontSize": 22,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "header26": {
    "fontSize": 26,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "header26MediumB2": {
    "fontSize": 26,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "header26SemiboldB2": {
    "fontSize": 26,
    "fontFamily": "sbsans_display_semi_bold",
    "letterSpacing": -0.0225
  },
  "header28": {
    "fontSize": 28,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "subhead15": {
    "fontSize": 15,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": -0.0225
  },
  "tabDocuments": {
    "fontSize": 14,
    "fontFamily": "sbsans_text_medium",
    "letterSpacing": 0.08928572,
    "fontStyle": "normal",
    "textTransform": "none"
  },
  "toolbarPopupMenuFilter": {
    "fontSize": 14,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "toolbarText": {
    "fontSize": 16,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225
  },
  "toolbarTextFilter": {
    "fontSize": 16,
    "fontFamily": "sbsans_text",
    "letterSpacing": -0.0225,
    "fontStyle": "bold"
  },
  "toogleTabTextAppearance": {
    "fontSize": 13,
    "fontFamily": "sbsans_text_semi_bold",
    "letterSpacing": -0.025,
    "fontStyle": "normal",
    "textTransform": "none"
  }
};

export const textSizes = {
  "dynamicEditTextSize": 15,
  "mediumTextSize": 16,
  "smediumTextSize": 14,
  "textSize13": 13,
  "textSize15": 15,
  "textSize16": 16
} as const;

export const spacing = {
  "activityHorizontalMargin": 16,
  "buttonTabSideMargin": 18,
  "catalogTopLayoutPaddingBottom": 15,
  "clockFaceMarginStart": 64,
  "contractsVisibilitySwitchMarginEnd": 10,
  "dialogEditSideMargin": 12,
  "dialogSideMargin": 16,
  "dynamicEditCatalogPaddingRight": 34,
  "dynamicEditPaddingTop": 5,
  "editTextBottomMargin": -8,
  "editTextSideMargin": -4,
  "fragmentTitleTopMargin": 11,
  "fragmentTitleTopMarginBig": 25,
  "gapLarge": 32,
  "gapMedium": 16,
  "gapSmall": 8,
  "gapSsmedium": 10,
  "gapXlarge": 48,
  "gapXsmall": 4,
  "gapXxsmall": 2,
  "gapXxxslarge": 64,
  "itemAccountHeaderPaddingBottom": 10,
  "itemArrowMarginRight": 10,
  "itemBottomMargin": 12,
  "itemButtonHideMargin": 10,
  "itemCardIndexRowMarginTop": 10,
  "itemCatalogPaddingBottom": 0,
  "itemCatalogPaddingTop": 22,
  "itemDynamicPaddingTop": 22,
  "itemLeftMargin": 20,
  "itemPaddingBottom": 12,
  "itemPaddingBottomBig": 20,
  "itemProfileSideMargin": 12,
  "itemRightMargin": 20,
  "itemRightMarginHalf": 10,
  "itemTextTopMargin": 10,
  "itemTextTopMarginHalf": 5,
  "itemTextTopMarginOneAndHalf": 15,
  "itemTopMargin": 12,
  "makePaymentBeforeGrayZonePaddingBottom": 32,
  "makePaymentGrayZonePaddingBottom": 15,
  "makePaymentGrayZonePaddingTop": 15,
  "makePaymentRequisitesPaddingTop": 15,
  "margin12": 12,
  "margin16": 16,
  "margin2": 2,
  "margin20": 20,
  "margin24": 24,
  "margin4": 4,
  "margin8": 8,
  "padding10": 10,
  "padding12": 12,
  "padding16": 16,
  "padding2": 2,
  "padding20": 20,
  "padding24": 24,
  "padding4": 4,
  "padding8": 8,
  "paymentButtonMargin": 8,
  "profileTitleSideMargin": 25,
  "separatorSideMargin": 12,
  "textStatementCurrencyMarginLeft": 4,
  "textStatementStatusPaddingSide": 10,
  "textStatementStatusPaddingTop": 1
} as const;

export const radii = {
  "btnCornerRadius": 10,
  "btnRoundedCornerRadius": 24,
  "buttonCornerRadius": 4,
  "buttonCornerRadiusBig": 12,
  "cornerRadius": 8,
  "cornerRadius16": 16,
  "cornerRadius20": 20,
  "cornerRadius24": 24,
  "labelCornerRadius": 20,
  "subtitleCornerRadius": 2,
  "subtitleShadowRadius": 2,
  "textCornerRadiusBox": 16
} as const;

export const sizes = {
  "backgroundGradientHeight": 225,
  "buttonBorderLineWidth": 1,
  "buttonBorderLineWidthThick": 2,
  "buttonEtcWidth": 70,
  "buttonHideSize": 20,
  "buttonSignAndForwardWidth": 90,
  "cardElevation": 6,
  "chipMinHeight": 36,
  "circularProgressBorder": 4,
  "contractsFooterHeight": 62,
  "defDrawerElevation": 10,
  "depositIndicatorHeight": 2,
  "dividerSize": 0.6,
  "imgIconSize": 30,
  "imgProfileSize": 36,
  "itemCardIndexRowTitleWidth": 85,
  "itemMenuHeight": 48,
  "paletteUnitSize": 40,
  "paymentButtonHeight": 40,
  "paymentButtonMoreWidth": 55,
  "sbbolLoadingIndicatorSize": 56,
  "sectionHeaderHeight": 50,
  "settingsAvatarSize": 40,
  "slidingPaneDetailPaneWidth": 300,
  "statusBarViewHeight": 25,
  "subtitleOutlineWidth": 2,
  "tabButtonHeight": 28
} as const;

export const typography = {
  fontFamilies,
  textSizes,
  scale: typographyScale,
} as const;

export const theme = {
  palette,
  light: lightColors,
  dark: darkColors,
  typography,
  spacing,
  radii,
  sizes,
} as const;

export type AppTheme = typeof theme;
export default theme;

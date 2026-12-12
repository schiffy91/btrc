#ifndef BTRC_WINUI_XAML_INTERFACES_H
#define BTRC_WINUI_XAML_INTERFACES_H
/* Every Windows Runtime interface the WinUI toolkit calls, by its full
 * metadata name, and every method it calls on each, by the name the
 * metadata gives it (or its Overload attribute's, for an overload). WinRT.c
 * resolves each interface's identifier and each method's slot from the
 * installed runtime when the toolkit is probed; the toolkit starts only if
 * all of them resolve.
 *
 * I(name, "Namespace.IInterface") declares an interface, or a delegate type
 * whose identifier an event handler answers to; M(name, method) one of an
 * interface's methods. A method's C signature is the cast at its call site, in
 * the WinRT ABI: properties are get_X(T*) and put_X(T), events add_X(handler,
 * EventRegistrationToken*) and remove_X(token), and every method returns an
 * HRESULT. */

#define BTRC_XAML_INTERFACES(I) \
	I(PropertyValueStatics, "Windows.Foundation.IPropertyValueStatics") \
	I(PropertyValue, "Windows.Foundation.IPropertyValue") \
	I(Closable, "Windows.Foundation.IClosable") \
	I(DispatcherQueueControllerStatics, "Microsoft.UI.Dispatching.IDispatcherQueueControllerStatics") \
	I(WindowsXamlManagerStatics, "Microsoft.UI.Xaml.Hosting.IWindowsXamlManagerStatics") \
	I(DesktopWindowXamlSourceFactory, "Microsoft.UI.Xaml.Hosting.IDesktopWindowXamlSourceFactory") \
	I(DesktopWindowXamlSource, "Microsoft.UI.Xaml.Hosting.IDesktopWindowXamlSource") \
	I(DesktopChildSiteBridge, "Microsoft.UI.Content.IDesktopChildSiteBridge") \
	I(DesktopSiteBridge, "Microsoft.UI.Content.IDesktopSiteBridge") \
	I(ApplicationFactory, "Microsoft.UI.Xaml.IApplicationFactory") \
	I(Application, "Microsoft.UI.Xaml.IApplication") \
	I(XamlMetadataProvider, "Microsoft.UI.Xaml.Markup.IXamlMetadataProvider") \
	I(ResourceDictionary, "Microsoft.UI.Xaml.IResourceDictionary") \
	I(UIElement, "Microsoft.UI.Xaml.IUIElement") \
	I(UIElementStatics, "Microsoft.UI.Xaml.IUIElementStatics") \
	I(Style, "Microsoft.UI.Xaml.IStyle") \
	I(DependencyObject, "Microsoft.UI.Xaml.IDependencyObject") \
	I(Brush, "Microsoft.UI.Xaml.Media.IBrush") \
	I(ImageSource, "Microsoft.UI.Xaml.Media.IImageSource") \
	I(FrameworkElement, "Microsoft.UI.Xaml.IFrameworkElement") \
	I(Panel, "Microsoft.UI.Xaml.Controls.IPanel") \
	I(CanvasFactory, "Microsoft.UI.Xaml.Controls.ICanvasFactory") \
	I(CanvasStatics, "Microsoft.UI.Xaml.Controls.ICanvasStatics") \
	I(StackPanelFactory, "Microsoft.UI.Xaml.Controls.IStackPanelFactory") \
	I(StackPanel, "Microsoft.UI.Xaml.Controls.IStackPanel") \
	I(Control, "Microsoft.UI.Xaml.Controls.IControl") \
	I(ContentControl, "Microsoft.UI.Xaml.Controls.IContentControl") \
	I(ButtonFactory, "Microsoft.UI.Xaml.Controls.IButtonFactory") \
	I(ButtonBase, "Microsoft.UI.Xaml.Controls.Primitives.IButtonBase") \
	I(TextBlock, "Microsoft.UI.Xaml.Controls.ITextBlock") \
	I(TypographyStatics, "Microsoft.UI.Xaml.Documents.ITypographyStatics") \
	I(ProgressRingFactory, "Microsoft.UI.Xaml.Controls.IProgressRingFactory") \
	I(ProgressRing, "Microsoft.UI.Xaml.Controls.IProgressRing") \
	I(ProgressBarFactory, "Microsoft.UI.Xaml.Controls.IProgressBarFactory") \
	I(ProgressBar, "Microsoft.UI.Xaml.Controls.IProgressBar") \
	I(RangeBase, "Microsoft.UI.Xaml.Controls.Primitives.IRangeBase") \
	I(RangeBaseValueChangedEventArgs, "Microsoft.UI.Xaml.Controls.Primitives.IRangeBaseValueChangedEventArgs") \
	I(SliderFactory, "Microsoft.UI.Xaml.Controls.ISliderFactory") \
	I(Slider, "Microsoft.UI.Xaml.Controls.ISlider") \
	I(ComboBoxFactory, "Microsoft.UI.Xaml.Controls.IComboBoxFactory") \
	I(ComboBox, "Microsoft.UI.Xaml.Controls.IComboBox") \
	I(ComboBoxItemFactory, "Microsoft.UI.Xaml.Controls.IComboBoxItemFactory") \
	I(Selector, "Microsoft.UI.Xaml.Controls.Primitives.ISelector") \
	I(ItemsControl, "Microsoft.UI.Xaml.Controls.IItemsControl") \
	I(TextBoxFactory, "Microsoft.UI.Xaml.Controls.ITextBoxFactory") \
	I(TextBox, "Microsoft.UI.Xaml.Controls.ITextBox") \
	I(KeyRoutedEventArgs, "Microsoft.UI.Xaml.Input.IKeyRoutedEventArgs") \
	I(Image, "Microsoft.UI.Xaml.Controls.IImage") \
	I(WriteableBitmapFactory, "Microsoft.UI.Xaml.Media.Imaging.IWriteableBitmapFactory") \
	I(WriteableBitmap, "Microsoft.UI.Xaml.Media.Imaging.IWriteableBitmap") \
	I(Border, "Microsoft.UI.Xaml.Controls.IBorder") \
	I(SolidColorBrushFactory, "Microsoft.UI.Xaml.Media.ISolidColorBrushFactory") \
	I(ScrollBar, "Microsoft.UI.Xaml.Controls.Primitives.IScrollBar") \
	I(ScrollEventArgs, "Microsoft.UI.Xaml.Controls.Primitives.IScrollEventArgs") \
	I(Shape, "Microsoft.UI.Xaml.Shapes.IShape") \
	I(Line, "Microsoft.UI.Xaml.Shapes.ILine") \
	I(Polygon, "Microsoft.UI.Xaml.Shapes.IPolygon") \
	I(Rectangle, "Microsoft.UI.Xaml.Shapes.IRectangle") \
	I(ToolTipServiceStatics, "Microsoft.UI.Xaml.Controls.IToolTipServiceStatics") \
	I(AutomationPropertiesStatics, "Microsoft.UI.Xaml.Automation.IAutomationPropertiesStatics") \
	I(RoutedEventHandler, "Microsoft.UI.Xaml.RoutedEventHandler") \
	I(KeyEventHandler, "Microsoft.UI.Xaml.Input.KeyEventHandler") \
	I(RangeBaseValueChangedEventHandler, "Microsoft.UI.Xaml.Controls.Primitives.RangeBaseValueChangedEventHandler") \
	I(SelectionChangedEventHandler, "Microsoft.UI.Xaml.Controls.SelectionChangedEventHandler") \
	I(TextChangedEventHandler, "Microsoft.UI.Xaml.Controls.TextChangedEventHandler") \
	I(ScrollEventHandler, "Microsoft.UI.Xaml.Controls.Primitives.ScrollEventHandler") \
	I(PointerEventHandler, "Microsoft.UI.Xaml.Input.PointerEventHandler")

#define BTRC_XAML_METHODS(M) \
	M(PropertyValueStatics, CreateString) \
	M(PropertyValueStatics, CreateDouble) \
	M(PropertyValue, GetString) \
	M(Closable, Close) \
	M(DispatcherQueueControllerStatics, CreateOnCurrentThread) \
	M(WindowsXamlManagerStatics, InitializeForCurrentThread) \
	M(DesktopWindowXamlSourceFactory, CreateInstance) \
	M(DesktopWindowXamlSource, put_Content) \
	M(DesktopWindowXamlSource, get_SiteBridge) \
	M(DesktopWindowXamlSource, Initialize) \
	M(DesktopChildSiteBridge, put_ResizePolicy) \
	M(DesktopSiteBridge, Show) \
	M(ApplicationFactory, CreateInstance) \
	M(Application, get_Resources) \
	M(XamlMetadataProvider, GetXamlType) \
	M(XamlMetadataProvider, GetXamlTypeByFullName) \
	M(XamlMetadataProvider, GetXmlnsDefinitions) \
	M(ResourceDictionary, get_MergedDictionaries) \
	M(UIElement, put_IsHitTestVisible) \
	M(UIElement, put_Opacity) \
	M(UIElement, Measure) \
	M(UIElement, get_DesiredSize) \
	M(UIElement, Focus) \
	M(UIElement, add_GotFocus) \
	M(UIElement, add_LostFocus) \
	M(UIElement, add_KeyDown) \
	M(UIElement, AddHandler) \
	M(UIElementStatics, get_PointerPressedEvent) \
	M(UIElementStatics, get_PointerReleasedEvent) \
	M(UIElementStatics, get_PointerCaptureLostEvent) \
	M(FrameworkElement, put_Width) \
	M(FrameworkElement, put_Style) \
	M(FrameworkElement, put_Height) \
	M(FrameworkElement, put_MinWidth) \
	M(FrameworkElement, put_MinHeight) \
	M(FrameworkElement, put_RequestedTheme) \
	M(FrameworkElement, put_HorizontalAlignment) \
	M(FrameworkElement, put_VerticalAlignment) \
	M(Panel, get_Children) \
	M(CanvasFactory, CreateInstance) \
	M(CanvasStatics, SetLeft) \
	M(CanvasStatics, SetTop) \
	M(StackPanelFactory, CreateInstance) \
	M(StackPanel, put_Orientation) \
	M(StackPanel, put_Spacing) \
	M(Control, put_FontSize) \
	M(Control, put_FontWeight) \
	M(Control, put_Foreground) \
	M(Control, put_Background) \
	M(Control, put_BorderThickness) \
	M(Control, put_IsEnabled) \
	M(Control, put_HorizontalContentAlignment) \
	M(ContentControl, put_Content) \
	M(ButtonFactory, CreateInstance) \
	M(ButtonBase, add_Click) \
	M(TextBlock, put_Text) \
	M(TextBlock, put_FontSize) \
	M(TextBlock, put_FontWeight) \
	M(TextBlock, put_Foreground) \
	M(TextBlock, put_TextWrapping) \
	M(TextBlock, put_TextAlignment) \
	M(TypographyStatics, SetNumeralAlignment) \
	M(ProgressRingFactory, CreateInstance) \
	M(ProgressRing, put_IsActive) \
	M(ProgressBarFactory, CreateInstance) \
	M(ProgressBar, put_ShowError) \
	M(ProgressBar, put_ShowPaused) \
	M(RangeBase, put_Minimum) \
	M(RangeBase, put_Maximum) \
	M(RangeBase, put_Value) \
	M(RangeBase, add_ValueChanged) \
	M(RangeBaseValueChangedEventArgs, get_NewValue) \
	M(SliderFactory, CreateInstance) \
	M(Slider, put_StepFrequency) \
	M(ComboBoxFactory, CreateInstance) \
	M(ComboBox, put_IsDropDownOpen) \
	M(ComboBox, put_PlaceholderText) \
	M(ComboBox, add_DropDownOpened) \
	M(ComboBox, add_DropDownClosed) \
	M(ComboBoxItemFactory, CreateInstance) \
	M(Selector, get_SelectedIndex) \
	M(Selector, put_SelectedIndex) \
	M(Selector, add_SelectionChanged) \
	M(ItemsControl, get_Items) \
	M(TextBoxFactory, CreateInstance) \
	M(TextBox, get_Text) \
	M(TextBox, put_Text) \
	M(TextBox, put_PlaceholderText) \
	M(TextBox, put_TextAlignment) \
	M(TextBox, add_TextChanged) \
	M(KeyRoutedEventArgs, get_Key) \
	M(KeyRoutedEventArgs, put_Handled) \
	M(Image, put_Source) \
	M(Image, put_Stretch) \
	M(WriteableBitmapFactory, CreateInstanceWithDimensions) \
	M(WriteableBitmap, get_PixelBuffer) \
	M(WriteableBitmap, Invalidate) \
	M(Border, put_Background) \
	M(Border, put_BorderBrush) \
	M(Border, put_BorderThickness) \
	M(Border, put_CornerRadius) \
	M(SolidColorBrushFactory, CreateInstanceWithColor) \
	M(ScrollBar, put_Orientation) \
	M(ScrollBar, put_ViewportSize) \
	M(ScrollBar, put_IndicatorMode) \
	M(ScrollBar, add_Scroll) \
	M(ScrollEventArgs, get_NewValue) \
	M(Shape, put_Fill) \
	M(Shape, put_Stroke) \
	M(Shape, put_StrokeThickness) \
	M(Shape, put_StrokeStartLineCap) \
	M(Shape, put_StrokeEndLineCap) \
	M(Line, put_X1) \
	M(Line, put_Y1) \
	M(Line, put_X2) \
	M(Line, put_Y2) \
	M(Polygon, get_Points) \
	M(Rectangle, put_RadiusX) \
	M(Rectangle, put_RadiusY) \
	M(ToolTipServiceStatics, SetToolTip) \
	M(AutomationPropertiesStatics, SetName)

/* Enumerations, as the WinRT ABI passes them. */
enum {
	BTRC_XAML_VISIBLE = 0,
	BTRC_XAML_COLLAPSED = 1,
	BTRC_XAML_ORIENTATION_VERTICAL = 0,
	BTRC_XAML_ORIENTATION_HORIZONTAL = 1,
	BTRC_XAML_ALIGN_LEFT = 0,
	BTRC_XAML_ALIGN_CENTER = 1,
	BTRC_XAML_ALIGN_RIGHT = 2,
	BTRC_XAML_ALIGN_STRETCH = 3,
	BTRC_XAML_TEXT_CENTER = 0,
	BTRC_XAML_TEXT_LEFT = 1,
	BTRC_XAML_TEXT_RIGHT = 2,
	BTRC_XAML_NO_WRAP = 1,
	BTRC_XAML_WRAP = 2,
	BTRC_XAML_THEME_DEFAULT = 0,
	BTRC_XAML_THEME_LIGHT = 1,
	BTRC_XAML_THEME_DARK = 2,
	BTRC_XAML_STRETCH_UNIFORM = 2,
	BTRC_XAML_SCROLL_MOUSE_INDICATOR = 2,
	BTRC_XAML_CAP_ROUND = 2,
	BTRC_XAML_FOCUS_PROGRAMMATIC = 3,
	BTRC_XAML_NUMERALS_TABULAR = 2,
	BTRC_XAML_RESIZE_CONTENT_TO_PARENT = 1,
	BTRC_XAML_KEY_ENTER = 13,
	BTRC_XAML_KEY_ESCAPE = 27
};
#endif

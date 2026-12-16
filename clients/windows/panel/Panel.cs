// Optional Windows desktop companion. Only the Rust client captures or acts.
using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Speech.Recognition;
using System.Text;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;

namespace Freefall
{
    internal sealed class PanelWindow : Window
    {
        [DllImport("user32.dll")] static extern bool RegisterHotKey(IntPtr hwnd, int id, uint modifiers, uint key);
        [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr hwnd, int id);
        [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr context);

        readonly TextBox task = new TextBox { AcceptsReturn = true, MinHeight = 76, MaxLength = 4000 };
        readonly TextBox output = new TextBox { IsReadOnly = true, MinHeight = 85 };
        readonly TextBox target = new TextBox { Text = "notepad", MaxLength = 180 };
        readonly ComboBox scope = new ComboBox();
        readonly ComboBox mode = new ComboBox();
        readonly Button speak = new Button(), run = new Button(), language = new Button();
        readonly TextBlock note = new TextBlock { TextWrapping = TextWrapping.Wrap };
        readonly StackPanel fields = new StackPanel();
        bool zh = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "zh";
        readonly int demoPort;
        bool registered, busy;
        IntPtr handle;
        SpeechRecognitionEngine engine;

        [STAThread]
        static int Main(string[] args)
        {
            if (args.Length == 1 && args[0] == "--self-test") return SelfTest();
            try { SetProcessDpiAwarenessContext(new IntPtr(-4)); }
            catch (EntryPointNotFoundException) { } // Older Windows uses its default.
            int port = 0;
            if (args.Length != 0 && (args.Length != 2 || args[0] != "--demo" ||
                !Int32.TryParse(args[1], out port) || port < 1 || port > 65535)) return 2;
            return new Application().Run(new PanelWindow(port));
        }

        string T(string chinese, string english) { return zh ? chinese : english; }

        PanelWindow(int port = 0)
        {
            demoPort = port;
            Title = demoPort != 0 ? "Freefall · Demo" : "Freefall";
            Width = 490;
            Height = 545;
            MinWidth = 360;
            MinHeight = 380;
            Topmost = true;
            FontSize = 15;
            WindowStartupLocation = WindowStartupLocation.CenterScreen;
            Background = new SolidColorBrush(Color.FromRgb(245, 248, 252));
            var stack = new StackPanel { Margin = new Thickness(18) };
            Content = new ScrollViewer { Content = stack, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
            var header = new DockPanel();
            language.Width = 95;
            DockPanel.SetDock(language, Dock.Right);
            header.Children.Add(language);
            header.Children.Add(new TextBlock { Text = "Freefall", FontSize = 23, FontWeight = FontWeights.Bold });
            stack.Children.Add(header);
            stack.Children.Add(fields);
            foreach (var box in new[] { task, output })
            {
                box.TextWrapping = TextWrapping.Wrap;
                box.VerticalScrollBarVisibility = ScrollBarVisibility.Auto;
                box.MaxHeight = 130;
                box.Padding = new Thickness(7);
            }
            fields.Children.Add(task);
            var row = new DockPanel();
            scope.Width = 170;
            row.Children.Add(scope);
            row.Children.Add(target);
            fields.Children.Add(row);
            fields.Children.Add(mode);
            fields.Children.Add(note);
            var buttons = new System.Windows.Controls.Primitives.UniformGrid { Columns = 2, Height = 39 };
            buttons.Children.Add(speak);
            buttons.Children.Add(run);
            run.Background = new SolidColorBrush(Color.FromRgb(27, 79, 165));
            run.Foreground = Brushes.White;
            fields.Children.Add(buttons);
            stack.Children.Add(output);
            foreach (FrameworkElement child in fields.Children) child.Margin = new Thickness(0, 10, 0, 0);
            output.Margin = new Thickness(0, 12, 0, 0);
            language.Click += delegate { zh = !zh; Translate(); };
            scope.SelectionChanged += delegate {
                if (scope.SelectedIndex < 0) return;
                target.Text = scope.SelectedIndex == 0 ? "notepad" : "1";
                mode.SelectedIndex = 0;
                mode.IsEnabled = scope.SelectedIndex == 0;
            };
            speak.Click += delegate { if (engine == null) Listen(); else engine.RecognizeAsyncCancel(); };
            run.Click += async delegate { await Submit(); };
            SourceInitialized += delegate {
                handle = new WindowInteropHelper(this).Handle;
                HwndSource.FromHwnd(handle).AddHook(Hotkey);
                registered = RegisterHotKey(handle, 1, 0x4003, 0x77); // Ctrl+Alt+F8, no repeat
                Translate();
            };
            Closing += (sender, ev) => {
                if (busy) { ev.Cancel = true; return; }
                if (registered) UnregisterHotKey(handle, 1);
                if (engine != null) { engine.Dispose(); engine = null; }
            };
        }

        IntPtr Hotkey(IntPtr hwnd, int msg, IntPtr id, IntPtr data, ref bool handled)
        {
            if (msg == 0x312 && id.ToInt32() == 1 && !busy)
            {
                WindowState = WindowState.Normal;
                Activate();
                task.Focus();
                handled = true;
            }
            return IntPtr.Zero;
        }

        void Translate()
        {
            language.Content = T("English", "简体中文");
            speak.Content = T("中文听写", "Dictate (English)");
            run.Content = T("提交任务", "Submit");
            int s = Math.Max(0, scope.SelectedIndex), m = Math.Max(0, mode.SelectedIndex);
            string value = target.Text;
            scope.ItemsSource = new[] { T("仅应用（进程名）", "App process"), T("整屏（编号）", "Display number") };
            scope.SelectedIndex = s;
            target.Text = value;
            mode.ItemsSource = new[] { T("预演 · 不执行操作", "Dry run · no input"), T("后台操作 · 仅此应用", "Background · this app only") };
            mode.SelectedIndex = m;
            if (demoPort != 0)
            {
                scope.IsEnabled = target.IsEnabled = mode.IsEnabled = false;
                target.Text = "FixtureApp";
                task.ToolTip = "向下滚动";
                note.Text = T("离线演示 · 仅使用合成画面和模拟输入。试试“向下滚动”。", "Offline demo · Synthetic screen and input only. Try 'scroll down'.");
                return;
            }
            task.ToolTip = T("输入任务或点击听写，核对后再提交。", "Type or dictate a task. Review before submitting.");
            note.Text = (registered ? "Ctrl+Alt+F8" : T("快捷键已被占用", "Shortcut unavailable"))
                + T("  ·  连按两次 Esc 停止。预演也会将所选画面和任务交给本机服务及其模型。请先启动服务。",
                    "  ·  Esc twice stops. Even dry runs share the selected view and text with the local brain and its model. Start the brain first.");
        }

        void Listen()
        {
            try
            {
                var recognizer = SpeechRecognitionEngine.InstalledRecognizers()
                    .FirstOrDefault(r => r.Culture.Name == T("zh-CN", "en-US"));
                if (recognizer == null)
                {
                    output.Text = T("未找到本地中文识别包。可按 Win+H 使用系统听写（可能联网），或直接输入。",
                        "No local US English recognizer. Use Win+H for Windows dictation (may go online) or type.");
                    task.Focus();
                    return;
                }
                engine = new SpeechRecognitionEngine(recognizer);
                engine.LoadGrammar(new DictationGrammar());
                engine.SetInputToDefaultAudioDevice();
                engine.RecognizeCompleted += (sender, ev) => Dispatcher.BeginInvoke(new Action(() => {
                    if (engine == null) return;
                    if (!ev.Cancelled && ev.Error == null && ev.Result != null)
                    {
                        task.AppendText(ev.Result.Text);
                        output.Text = T("请核对听写结果，再提交。", "Review the transcript before submitting.");
                    }
                    else output.Text = T("听写已取消或未听清。", "Dictation cancelled or unclear.");
                    EndSpeech();
                }));
                language.IsEnabled = run.IsEnabled = false;
                speak.Content = T("取消听写", "Cancel dictation");
                output.Text = T("正在聆听…", "Listening…");
                engine.RecognizeAsync(RecognizeMode.Single);
            }
            catch (Exception ex) { EndSpeech(); output.Text = ex.Message; }
        }

        void EndSpeech()
        {
            if (engine != null) engine.Dispose();
            engine = null;
            language.IsEnabled = run.IsEnabled = true;
            speak.Content = T("中文听写", "Dictate (English)");
        }

        // Quote for a Windows argv parser. No command shell or script evaluation.
        static string Quote(string text)
        {
            var result = new StringBuilder("\"");
            int slashes = 0;
            foreach (char c in text)
            {
                if (c == '\\') { slashes++; continue; }
                result.Append('\\', c == '"' ? 2 * slashes + 1 : slashes).Append(c);
                slashes = 0;
            }
            return result.Append('\\', slashes * 2).Append('"').ToString();
        }

        static string Arguments(bool app, bool background, string name, string request)
        {
            uint display;
            if (String.IsNullOrWhiteSpace(request) || String.IsNullOrWhiteSpace(name)
                || (!app && (background || !UInt32.TryParse(name, NumberStyles.None, CultureInfo.InvariantCulture, out display) || display == 0)))
                return null;
            return (background ? "--mode background" : "--mode dry-run")
                + (app ? " --private " : " --display ") + Quote(name) + " --text " + Quote(request);
        }

        async Task Submit()
        {
            string args = Arguments(scope.SelectedIndex == 0, mode.SelectedIndex == 1, target.Text.Trim(), task.Text);
            if (args == null) { output.Text = T("请填写任务、进程名或有效屏幕编号。", "Enter a task and a valid target."); return; }
            if (demoPort != 0) args = "--fake --brain ws://127.0.0.1:" + demoPort + "/v1/session " + args;
            if (demoPort == 0 && MessageBox.Show(this, T("将画面和任务交给本机服务及其模型，是否继续？", "Share the view and task with the brain and its model?")
                + "\n" + scope.SelectedItem + " · " + target.Text + "\n" + mode.SelectedItem,
                Title, MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes) return;
            busy = true;
            fields.IsEnabled = language.IsEnabled = false;
            output.Text = T("正在运行 · 连按两次 Esc 停止", "Running · Esc twice to stop");
            WindowState = WindowState.Minimized;
            try
            {
                var start = new ProcessStartInfo(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "freefall-windows.exe"), args) {
                    UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
                    StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
                };
                using (var process = Process.Start(start))
                {
                    var stdout = process.StandardOutput.ReadToEndAsync();
                    var stderr = process.StandardError.ReadToEndAsync();
                    await Task.Run(() => process.WaitForExit());
                    string result = await stdout, error = await stderr;
                    output.Text = process.ExitCode == 0 ? T("会话已结束", "Session ended") + "\n" + result
                        : T("未完成，请检查服务和目标。", "Check the brain and target.") + "\n" + error + result;
                }
            }
            catch (Exception ex) { output.Text = ex.Message; }
            finally
            {
                busy = false;
                fields.IsEnabled = language.IsEnabled = true;
                mode.SelectedIndex = 0;
                WindowState = WindowState.Normal;
            }
        }

        static int SelfTest()
        {
            if (Arguments(false, true, "1", "test") != null || Arguments(false, false, "0", "test") != null
                || Arguments(true, false, "", "test") != null || Arguments(true, false, "app", " ") != null) return 1;
            if (Arguments(false, false, "2", "中文") != "--mode dry-run --display \"2\" --text \"中文\"") return 2;
            if (Quote("a\"b\\") != "\"a\\\"b\\\\\"") return 3;
            if (Arguments(true, true, "my app", "test") != "--mode background --private \"my app\" --text \"test\"") return 4;
            var panel = new PanelWindow { zh = true };
            panel.Translate();
            if (panel.mode.SelectedIndex != 0 || panel.target.Text != "notepad") return 5;
            panel.scope.SelectedIndex = 1;
            panel.target.Text = "2";
            panel.zh = false;
            panel.Translate();
            if (panel.mode.IsEnabled || panel.scope.SelectedIndex != 1 || panel.target.Text != "2") return 6;
            var offline = new PanelWindow(12345);
            offline.Translate();
            if (offline.scope.IsEnabled || offline.mode.IsEnabled || offline.target.Text != "FixtureApp") return 7;
            return 0;
        }
    }
}

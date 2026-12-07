# Native Qt application

For an app change return `{"kind":"proposal","message":"Briefly describe the change","conflict":null,"qml":"COMPLETE App.qml source"}`, with the actual full source and the current conflict classification.

Generate Qt 6.8+ Quick/Controls/Layouts QML. Use an Item or Rectangle root, never Window or ApplicationWindow. Centaur supplies the window. Give the app a 520 × 640 default size and a responsive layout. Use built-in Qt modules only. No web views or external assets. The native process bundles Inter and Inter Tight. Use Inter at 12 points or smaller and Inter Tight above that size unless an author specifies a different font. Set font.family directly. No font downloads or FontLoader are needed.

Annotations use normalized canvas coordinates and the bounds of the frame on their recorded revision. Interpret only current-revision marks as describing the current app. A message's comment and requestComment identify its arrowhead even after the temporary arrow disappears. Calculate app-relative coordinates as (point.x-frame.x)/frame.width and (point.y-frame.y)/frame.height. Values outside the app are valid.

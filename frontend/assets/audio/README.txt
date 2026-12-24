BloodBridge Audio Assets
-------------------------
By default, BloodBridge uses the browser's built-in Web Speech API
(speechSynthesis) in Telugu, Hindi, English, Tamil, and Kannada so audio
guidance works with zero download size.

If you want to supply pre-recorded fallback prompts for devices without a
local regional voice pack, place short MP3/OGG clips here (e.g.
`welcome_te.mp3`, `sos_hi.mp3`) and point `voice.js` to play them when
`speechSynthesis` has no matching voice.

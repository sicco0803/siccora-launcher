// Siccora Launcher - Schutzskript. Laeuft vor jedem Plugin-Code (vom Launcher eingefuegt).
// WebRTC umgeht die Inhaltsrichtlinie (CSP) und war im Sandbox-Test das einzige Leck:
// ueber STUN/TURN liessen sich Daten nach aussen schicken. Plugins brauchen es nicht.
(() => {
  const kill = ['RTCPeerConnection', 'webkitRTCPeerConnection', 'RTCDataChannel', 'RTCRtpSender',
    'RTCRtpReceiver', 'RTCIceCandidate', 'RTCSessionDescription', 'RTCRtpTransceiver', 'RTCSctpTransport',
    'RTCDtlsTransport', 'RTCIceTransport', 'RTCCertificate', 'RTCEncodedAudioFrame', 'RTCEncodedVideoFrame',
    'RTCPeerConnectionIceEvent', 'RTCDataChannelEvent', 'RTCTrackEvent', 'RTCDTMFSender'];
  for (const k of kill) {
    try { Object.defineProperty(window, k, { value: undefined, writable: false, configurable: false }); } catch (e) { /* weiter */ }
  }
  // Kamera/Mikrofon/Bildschirm gibt es fuer Plugins ebenfalls nicht
  try {
    if (navigator.mediaDevices) Object.defineProperty(navigator, 'mediaDevices', { value: undefined, configurable: false });
  } catch (e) { /* weiter */ }
})();

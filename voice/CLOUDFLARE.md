# Share the Pi voice app over HTTPS

The temporary demo uses a Cloudflare Quick Tunnel on the Mac. It forwards to the Pi voice app over SSH. The public URL depends on both processes running on the Mac. Guests open the full invite and can send typed or recorded questions immediately.

To give the app a stable hostname and remove the Mac from the request path, set up a named Cloudflare Tunnel and run `cloudflared` on the same Pi as the voice app. A named tunnel requires a Cloudflare account with an active domain. [Cloudflare Tunnel setup](https://developers.cloudflare.com/tunnel/get-started/)

## Set up a named tunnel

1. Start the voice app using the [Pi setup instructions](README.md). On the Pi, `curl -fsS http://127.0.0.1:8765/ >/dev/null` should succeed once both models are ready.
2. In the Cloudflare dashboard, open **Networking → Tunnels** and create a tunnel called `pi-voice`.
3. Open its **Routes** tab, choose **Add route → Published application**, and choose a first-level subdomain such as `voice` on your active domain. Set the service URL to `http://127.0.0.1:8765`. Leave the path empty so both the page and its API use the same hostname.
4. On the Pi, check `dpkg --print-architecture`. Install the Linux `.deb` from Cloudflare for **ARM** on `armhf`, or **ARM64** on `arm64`. [Cloudflare downloads](https://developers.cloudflare.com/tunnel/downloads/)
5. Copy the connector token from the tunnel's installation command. On the Pi, run the following in Bash and paste only the token at the hidden prompt. Keep the connector running while the URL is in use. [Cloudflare token-file option](https://developers.cloudflare.com/tunnel/reference/run-parameters/#token-file)

   ```sh
   install -d -m 700 ~/.config/pi-voice
   if read -rsp 'Cloudflare connector token: ' pi_voice_tunnel_token && [[ -n "$pi_voice_tunnel_token" ]]; then
       if token_file=$(mktemp ~/.config/pi-voice/cloudflared-token.XXXXXXXX) &&
           printf '%s\n' "$pi_voice_tunnel_token" > "$token_file" &&
           mv "$token_file" ~/.config/pi-voice/cloudflared-token; then
           cloudflared tunnel run --token-file ~/.config/pi-voice/cloudflared-token
       fi
       unset pi_voice_tunnel_token
   fi
   ```

For a deployment that survives SSH disconnects, run `cloudflared` as a service and keep the voice app running under systemd too. The dashboard provides a Linux service installation command under the tunnel's connector setup. [Cloudflare Tunnel setup](https://developers.cloudflare.com/tunnel/get-started/)

## Verify the public URL

1. Confirm the dashboard shows a healthy connector. Open `https://voice.example.com/`, substituting your chosen hostname, from a browser outside the Pi's network.
2. Confirm calls without the pairing code still receive HTTP `403`.

   ```sh
   curl -sS -o /dev/null -w '%{http_code}\n' -X POST https://voice.example.com/turn
   ```

3. Open a complete invite and submit a short typed question. Verify that the reply appears and the audio plays. Then allow microphone access, record a short follow-up, and verify an on-screen transcript and audible reply.
4. Check that the browser receives events while the reply is being generated. Cloudflare Tunnel uses the `text/event-stream` response content type to identify live streams. Quick Tunnels do not support server-sent events. [Tunnel streaming troubleshooting](https://developers.cloudflare.com/tunnel/troubleshooting/) · [Quick Tunnel limits](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

Share the full invitation with the people using the demo. Keep the named tunnel connector token on the Pi.

## Send a link guests can open directly

Append `/join/PAIRING_CODE` to the HTTPS hostname and replace `PAIRING_CODE` with the current code. The browser uses the invitation automatically, and guests can copy the full link from the address bar. Share the complete invitation with your demo guests. A Pi voice service restart revokes earlier invitations.

For the temporary deployment using the `pi-voice-bench` service, retrieve the current code from your Mac:

```sh
ssh bird@100.101.144.87 'sudo journalctl _SYSTEMD_USER_UNIT=pi-voice-bench.service -o cat --no-pager | grep "^Phone pairing code:" | tail -1'
```

A Cloudflare Quick Tunnel provides a temporary HTTPS address for testing without a domain. On a Quick Tunnel the browser uses newline-delimited JSON, which Cloudflare can buffer until the answer finishes. Use a named tunnel for a stable hostname and live audio streaming.

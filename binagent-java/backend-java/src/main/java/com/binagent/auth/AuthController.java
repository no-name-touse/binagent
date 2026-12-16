package com.binagent.auth;

import com.binagent.auth.AuthDtos.*;
import com.binagent.auth.AuthEntities.User;
import com.binagent.auth.AuthService.LoginResult;
import com.binagent.config.BinAgentProperties;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseCookie;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
@RequiredArgsConstructor
public class AuthController {

    private final AuthService authService;
    private final BinAgentProperties properties;

    @PostMapping("/auth/email-code")
    public CodeOutput emailCode(@Valid @RequestBody EmailInput payload, HttpServletRequest request) {
        return authService.sendEmailCode(payload.normalizedEmail(), clientIp(request));
    }

    @PostMapping("/auth/login")
    public UserOutput login(
            @Valid @RequestBody LoginInput payload, HttpServletRequest request, HttpServletResponse response) {
        String prev = AuthSessionFilter.extractCookie(request, properties.getCookieName());
        LoginResult res = authService.loginWithEmailCode(payload, clientIp(request), prev);
        setSessionCookie(response, res.sessionToken());
        return res.user();
    }

    @PostMapping("/auth/password/setup")
    public UserOutput setupPassword(
            @AuthenticationPrincipal User user,
            @Valid @RequestBody PasswordInput payload,
            HttpServletResponse response) {
        LoginResult res = authService.setupPassword(user, payload.password());
        setSessionCookie(response, res.sessionToken());
        return res.user();
    }

    @PostMapping("/auth/password-login")
    public UserOutput passwordLogin(
            @Valid @RequestBody PasswordLoginInput payload,
            HttpServletRequest request,
            HttpServletResponse response) {
        String prev = AuthSessionFilter.extractCookie(request, properties.getCookieName());
        LoginResult res = authService.loginWithPassword(payload, clientIp(request), prev);
        setSessionCookie(response, res.sessionToken());
        return res.user();
    }

    @GetMapping("/auth/me")
    public UserOutput me(@AuthenticationPrincipal User user) {
        return authService.toView(user);
    }

    @PostMapping("/auth/logout")
    public MessageOutput logout(HttpServletRequest request, HttpServletResponse response) {
        authService.logout(AuthSessionFilter.extractCookie(request, properties.getCookieName()));
        clearSessionCookie(response);
        return new MessageOutput("已退出登录");
    }

    @PatchMapping("/users/me")
    public UserOutput updateProfile(
            @AuthenticationPrincipal User user, @Valid @RequestBody ProfileInput payload) {
        return authService.updateNickname(user.getId(), payload.cleanNickname());
    }

    @PostMapping("/auth/password/reset-code")
    public CodeOutput sendResetCode(@Valid @RequestBody EmailInput payload, HttpServletRequest request) {
        return authService.sendResetCode(payload.normalizedEmail(), clientIp(request));
    }

    @PostMapping("/auth/password/reset")
    public MessageOutput resetPassword(
            @Valid @RequestBody PasswordResetInput payload,
            HttpServletRequest request,
            HttpServletResponse response) {
        MessageOutput output = authService.resetPassword(payload, clientIp(request));
        clearSessionCookie(response);
        return output;
    }

    private void setSessionCookie(HttpServletResponse response, String token) {
        boolean secure = "production".equalsIgnoreCase(properties.getEnvironment()) && properties.isCookieSecure();
        ResponseCookie cookie = ResponseCookie.from(properties.getCookieName(), token)
                .httpOnly(true)
                .secure(secure)
                .sameSite("Lax")
                .path("/")
                .maxAge(properties.getSessionSeconds())
                .build();
        response.addHeader(HttpHeaders.SET_COOKIE, cookie.toString());
    }

    private void clearSessionCookie(HttpServletResponse response) {
        boolean secure = "production".equalsIgnoreCase(properties.getEnvironment()) && properties.isCookieSecure();
        ResponseCookie cookie = ResponseCookie.from(properties.getCookieName(), "")
                .httpOnly(true)
                .secure(secure)
                .sameSite("Lax")
                .path("/")
                .maxAge(0)
                .build();
        response.addHeader(HttpHeaders.SET_COOKIE, cookie.toString());
    }

    private static String clientIp(HttpServletRequest request) {
        return request.getRemoteAddr() == null ? "unknown" : request.getRemoteAddr();
    }
}

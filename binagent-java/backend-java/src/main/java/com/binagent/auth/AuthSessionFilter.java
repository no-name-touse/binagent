package com.binagent.auth;

import com.binagent.auth.AuthEntities.User;
import com.binagent.common.ApiException;
import com.binagent.config.BinAgentProperties;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.Cookie;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import lombok.RequiredArgsConstructor;
import org.springframework.http.MediaType;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Stateless HttpOnly cookie filter + Origin CSRF guard + security response headers.
 */
@Component
@RequiredArgsConstructor
public class AuthSessionFilter extends OncePerRequestFilter {

    private static final Set<String> SAFE_METHODS = Set.of("GET", "HEAD", "OPTIONS");
    private static final Set<String> PUBLIC_PATHS = Set.of(
            "/api/health",
            "/api/auth/email-code",
            "/api/auth/login",
            "/api/auth/password-login",
            "/api/auth/logout",
            "/api/auth/password/reset-code",
            "/api/auth/password/reset"
    );

    private final AuthService authService;
    private final BinAgentProperties properties;
    private final ObjectMapper objectMapper;

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        response.setHeader("X-Content-Type-Options", "nosniff");
        response.setHeader("Referrer-Policy", "strict-origin-when-cross-origin");
        if (!response.containsHeader("Cache-Control")) {
            response.setHeader("Cache-Control", "no-store");
        }

        if (!SAFE_METHODS.contains(request.getMethod())) {
            String origin = request.getHeader("Origin");
            if (origin != null && !properties.getAllowedOrigins().contains(origin)) {
                writeError(response, 403, "请求来源不受信任");
                return;
            }
        }

        String path = request.getRequestURI();
        if (PUBLIC_PATHS.contains(path) || !path.startsWith("/api/")) {
            chain.doFilter(request, response);
            return;
        }

        String token = extractCookie(request, properties.getCookieName());
        boolean requirePassword = !"/api/auth/me".equals(path) && !"/api/auth/password/setup".equals(path);
        try {
            User user = authService.authenticateByToken(token, requirePassword);
            var auth = new UsernamePasswordAuthenticationToken(user, null, List.of());
            SecurityContextHolder.getContext().setAuthentication(auth);
            chain.doFilter(request, response);
        } catch (ApiException ex) {
            writeError(response, ex.getStatus().value(), ex.getMessage());
        } finally {
            SecurityContextHolder.clearContext();
        }
    }

    public static String extractCookie(HttpServletRequest request, String name) {
        Cookie[] cookies = request.getCookies();
        if (cookies == null) return null;
        return Arrays.stream(cookies)
                .filter(c -> name.equals(c.getName()))
                .map(Cookie::getValue)
                .findFirst()
                .orElse(null);
    }

    private void writeError(HttpServletResponse response, int status, String detail) throws IOException {
        response.setStatus(status);
        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        response.setCharacterEncoding("UTF-8");
        objectMapper.writeValue(response.getWriter(), Map.of("detail", detail));
    }
}

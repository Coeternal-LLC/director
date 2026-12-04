// Package config reads all settings from environment variables, so the same image runs anywhere.
package config

import (
	"encoding/json"
	"fmt"
	"os"
	"strconv"
	"time"
)

type Config struct {
	// Model backend (any OpenAI-compatible endpoint)
	ModelBaseURL    string
	ModelAPIKey     string
	ModelName       string
	ReasoningEffort string
	MaxTokens       int
	Temperature     float64
	Seed            int
	ModelTimeout    time.Duration
	// JSON sent as the request's `provider` field. Phala: require verified, channel-bound TEE
	// serving. OpenRouter would take e.g. {"order":["near-ai"],"allow_fallbacks":false,"require_parameters":true}
	ModelProvider any

	CharterPath  string
	TriggerToken string
	DataDir      string
	Listen       string
	DstackSocket string

	// Provenance, set at build time
	ServiceVersion string
}

// Version is set at build time with -ldflags "-X .../config.Version=<commit>".
var Version = "dev"

func env(name, def string) string {
	if v := os.Getenv(name); v != "" {
		return v
	}
	return def
}

func Load() (Config, error) {
	c := Config{
		ModelBaseURL:    env("MODEL_BASE_URL", "https://inference.phala.com/v1"),
		ModelAPIKey:     os.Getenv("MODEL_API_KEY"),
		ModelName:       env("MODEL_NAME", "qwen/qwen3.8-27b"),
		ReasoningEffort: env("REASONING_EFFORT", "high"),
		CharterPath:     env("CHARTER_PATH", "/app/charter/CHARTER.md"),
		TriggerToken:    os.Getenv("TRIGGER_TOKEN"),
		DataDir:         env("DATA_DIR", "/data"),
		Listen:          env("LISTEN", ":8080"),
		DstackSocket:    env("DSTACK_SOCKET", "/var/run/dstack.sock"),
		ServiceVersion:  env("SERVICE_VERSION", Version),
	}
	var err error
	if c.MaxTokens, err = strconv.Atoi(env("MAX_TOKENS", "16000")); err != nil {
		return c, fmt.Errorf("MAX_TOKENS: %w", err)
	}
	if c.Temperature, err = strconv.ParseFloat(env("TEMPERATURE", "0"), 64); err != nil {
		return c, fmt.Errorf("TEMPERATURE: %w", err)
	}
	if c.Seed, err = strconv.Atoi(env("SEED", "42")); err != nil {
		return c, fmt.Errorf("SEED: %w", err)
	}
	secs, err := strconv.ParseFloat(env("MODEL_TIMEOUT_S", "600"), 64)
	if err != nil {
		return c, fmt.Errorf("MODEL_TIMEOUT_S: %w", err)
	}
	c.ModelTimeout = time.Duration(secs * float64(time.Second))
	if p := env("MODEL_PROVIDER", `{"aci_verified":true}`); p != "none" {
		if err := json.Unmarshal([]byte(p), &c.ModelProvider); err != nil {
			return c, fmt.Errorf("MODEL_PROVIDER: %w", err)
		}
	}
	return c, nil
}

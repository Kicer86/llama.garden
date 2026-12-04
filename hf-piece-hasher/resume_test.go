package main

import (
	"crypto/sha1"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestWritePiecesCacheAtomically(t *testing.T) {
	cachePath := filepath.Join(t.TempDir(), "nested", "file.pieces")
	pieces := sha1.Sum([]byte("piece"))

	if err := writePiecesCache(cachePath, pieces[:]); err != nil {
		t.Fatalf("writePiecesCache() failed: %v", err)
	}

	got, err := os.ReadFile(cachePath)
	if err != nil {
		t.Fatalf("read cache: %v", err)
	}
	if string(got) != string(pieces[:]) {
		t.Fatalf("cache contains %x, want %x", got, pieces)
	}

	matches, err := filepath.Glob(cachePath + ".tmp-*")
	if err != nil {
		t.Fatal(err)
	}
	if len(matches) != 0 {
		t.Fatalf("temporary cache files remain: %v", matches)
	}
}

func TestRunCheckpointsCompletedFile(t *testing.T) {
	content := []byte("abcdefgh")
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write(content)
	}))
	defer server.Close()

	cachePath := filepath.Join(t.TempDir(), "file.pieces")
	completionPath := filepath.Join(t.TempDir(), "file.downloaded")
	spec := Spec{
		PieceLength: 4,
		Files: []FileSpec{{
			Index:           7,
			URL:             server.URL,
			Size:            int64(len(content)),
			PiecesPath:      cachePath,
			CompletionPath:  completionPath,
			CompletionValue: "/seed/file",
		}},
		NumWorkers: 1,
		ChunkSize:  3,
		MaxRetries: 1,
	}

	stdinReader, stdinWriter, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	stdoutReader, stdoutWriter, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	originalStdin := os.Stdin
	originalStdout := os.Stdout
	defer func() {
		os.Stdin = originalStdin
		os.Stdout = originalStdout
		stdinReader.Close()
		stdoutReader.Close()
		stdoutWriter.Close()
	}()

	if err := json.NewEncoder(stdinWriter).Encode(spec); err != nil {
		t.Fatal(err)
	}
	if err := stdinWriter.Close(); err != nil {
		t.Fatal(err)
	}
	os.Stdin = stdinReader
	os.Stdout = stdoutWriter

	if err := run(); err != nil {
		t.Fatalf("run() failed: %v", err)
	}
	if err := stdoutWriter.Close(); err != nil {
		t.Fatal(err)
	}
	stdoutPieces, err := io.ReadAll(stdoutReader)
	if err != nil {
		t.Fatal(err)
	}
	cachedPieces, err := os.ReadFile(cachePath)
	if err != nil {
		t.Fatalf("read checkpoint: %v", err)
	}
	if string(cachedPieces) != string(stdoutPieces) {
		t.Fatalf("checkpoint %x differs from stdout %x", cachedPieces, stdoutPieces)
	}
	completionValue, err := os.ReadFile(completionPath)
	if err != nil {
		t.Fatalf("read completion marker: %v", err)
	}
	if string(completionValue) != "/seed/file" {
		t.Fatalf("completion marker is %q", completionValue)
	}
}

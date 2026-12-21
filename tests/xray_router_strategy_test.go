package router

import (
	"context"
	"testing"

	"github.com/xtls/xray-core/app/observatory"
	"github.com/xtls/xray-core/features/extension"
	"google.golang.org/protobuf/proto"
)

// multiExitTestObserver supplies deterministic Observatory measurements. These
// tests exercise Xray's actual strategy implementations without sockets,
// REALITY handshakes, network timing, or changes to production code.
type multiExitTestObserver struct {
	result *observatory.ObservationResult
}

func (o *multiExitTestObserver) GetObservation(context.Context) (proto.Message, error) {
	return o.result, nil
}

// Start and Close satisfy Xray's feature lifecycle. The deterministic observer
// owns no resources and needs no background work.
func (o *multiExitTestObserver) Start() error {
	return nil
}

func (o *multiExitTestObserver) Type() interface{} {
	return extension.ObservatoryType()
}

func (o *multiExitTestObserver) Close() error {
	return nil
}

func TestMultiExitLeastPingSelectsLowestLiveDelay(t *testing.T) {
	observer := &multiExitTestObserver{result: &observatory.ObservationResult{
		Status: []*observatory.OutboundStatus{
			{OutboundTag: "mx-exit-slow", Alive: true, Delay: 145},
			{OutboundTag: "unrelated-fast", Alive: true, Delay: 1},
			{OutboundTag: "mx-exit-dead", Alive: false, Delay: 2},
			{OutboundTag: "mx-exit-fast", Alive: true, Delay: 32},
		},
	}}

	strategy := &LeastPingStrategy{ctx: context.Background(), observatory: observer}
	got := strategy.PickOutbound([]string{"mx-exit-slow", "mx-exit-dead", "mx-exit-fast"})
	if got != "mx-exit-fast" {
		t.Fatalf("leastPing selected %q; want mx-exit-fast (lowest live delay)", got)
	}
}

func TestMultiExitLeastLoadSelectsLowestHealthDeviation(t *testing.T) {
	observer := &multiExitTestObserver{result: &observatory.ObservationResult{
		Status: []*observatory.OutboundStatus{
			{
				OutboundTag: "mx-exit-low-jitter", Alive: true, Delay: 110,
				HealthPing: &observatory.HealthPingMeasurementResult{
					All: 20, Fail: 0, Average: 110, Deviation: 4,
				},
			},
			{
				OutboundTag: "mx-exit-fast-average", Alive: true, Delay: 28,
				HealthPing: &observatory.HealthPingMeasurementResult{
					All: 20, Fail: 0, Average: 28, Deviation: 35,
				},
			},
			{
				OutboundTag: "mx-exit-dead", Alive: false, Delay: 1,
				HealthPing: &observatory.HealthPingMeasurementResult{
					All: 20, Fail: 0, Average: 1, Deviation: 1,
				},
			},
			{
				OutboundTag: "unrelated", Alive: true, Delay: 2,
				HealthPing: &observatory.HealthPingMeasurementResult{
					All: 20, Fail: 0, Average: 2, Deviation: 1,
				},
			},
		},
	}}

	strategy := NewLeastLoadStrategy(&StrategyLeastLoadConfig{Expected: 1})
	strategy.ctx = context.Background()
	strategy.observer = observer

	got := strategy.GetPrincipleTarget([]string{
		"mx-exit-low-jitter", "mx-exit-fast-average", "mx-exit-dead",
	})
	if len(got) != 1 || got[0] != "mx-exit-low-jitter" {
		t.Fatalf("leastLoad selected %v; want only mx-exit-low-jitter (lowest HealthPing deviation)", got)
	}
}

func TestMultiExitRandomSelectsOnlyLiveCandidates(t *testing.T) {
	observer := &multiExitTestObserver{result: &observatory.ObservationResult{
		Status: []*observatory.OutboundStatus{
			{OutboundTag: "mx-exit-a", Alive: true},
			{OutboundTag: "mx-exit-dead", Alive: false},
			{OutboundTag: "unrelated", Alive: true},
		},
	}}

	strategy := &RandomStrategy{ctx: context.Background(), observatory: observer}
	allowed := map[string]bool{
		"mx-exit-a":       true,
		"mx-exit-unknown": true, // Xray treats candidates absent from Observatory as alive.
	}
	candidates := []string{"mx-exit-a", "mx-exit-dead", "mx-exit-unknown"}

	// Random selection is intentionally not distribution-tested: the invariant
	// is that every selected tag belongs to the eligible candidate set.
	for i := 0; i < 100; i++ {
		got := strategy.PickOutbound(candidates)
		if !allowed[got] {
			t.Fatalf("random selected %q; want a live eligible candidate", got)
		}
	}
}

func TestMultiExitRandomReturnsEmptyWhenAllCandidatesAreDead(t *testing.T) {
	observer := &multiExitTestObserver{result: &observatory.ObservationResult{
		Status: []*observatory.OutboundStatus{
			{OutboundTag: "mx-exit-dead-a", Alive: false},
			{OutboundTag: "mx-exit-dead-b", Alive: false},
		},
	}}

	strategy := &RandomStrategy{ctx: context.Background(), observatory: observer}
	if got := strategy.PickOutbound([]string{"mx-exit-dead-a", "mx-exit-dead-b"}); got != "" {
		t.Fatalf("random selected %q with no live candidates; want empty tag", got)
	}
}

func TestMultiExitRoundRobinCyclesThroughLiveCandidates(t *testing.T) {
	observer := &multiExitTestObserver{result: &observatory.ObservationResult{
		Status: []*observatory.OutboundStatus{
			{OutboundTag: "mx-exit-a", Alive: true},
			{OutboundTag: "mx-exit-dead", Alive: false},
			{OutboundTag: "mx-exit-b", Alive: true},
		},
	}}

	strategy := &RoundRobinStrategy{ctx: context.Background(), observatory: observer}
	candidates := []string{"mx-exit-a", "mx-exit-dead", "mx-exit-b"}
	want := []string{"mx-exit-a", "mx-exit-b", "mx-exit-a", "mx-exit-b", "mx-exit-a"}
	for i, expected := range want {
		if got := strategy.PickOutbound(candidates); got != expected {
			t.Fatalf("roundRobin selection %d = %q; want %q", i, got, expected)
		}
	}
}

func TestMultiExitRoundRobinReturnsEmptyWhenAllCandidatesAreDead(t *testing.T) {
	observer := &multiExitTestObserver{result: &observatory.ObservationResult{
		Status: []*observatory.OutboundStatus{
			{OutboundTag: "mx-exit-dead-a", Alive: false},
			{OutboundTag: "mx-exit-dead-b", Alive: false},
		},
	}}

	strategy := &RoundRobinStrategy{ctx: context.Background(), observatory: observer}
	if got := strategy.PickOutbound([]string{"mx-exit-dead-a", "mx-exit-dead-b"}); got != "" {
		t.Fatalf("roundRobin selected %q with no live candidates; want empty tag", got)
	}
}

func TestMultiExitRoundRobinAdaptsToChangingCandidateSet(t *testing.T) {
	observer := &multiExitTestObserver{result: &observatory.ObservationResult{
		Status: []*observatory.OutboundStatus{
			{OutboundTag: "mx-exit-a", Alive: true},
			{OutboundTag: "mx-exit-b", Alive: true},
			{OutboundTag: "mx-exit-c", Alive: true},
		},
	}}
	strategy := &RoundRobinStrategy{ctx: context.Background(), observatory: observer}

	// The index is retained by Xray between calls and reduced modulo the
	// current candidate count. Verify behavior as candidates disappear/return.
	cases := []struct {
		candidates []string
		want       string
	}{
		{[]string{"mx-exit-a", "mx-exit-b", "mx-exit-c"}, "mx-exit-a"},
		{[]string{"mx-exit-b", "mx-exit-c"}, "mx-exit-c"},
		{[]string{"mx-exit-a", "mx-exit-b", "mx-exit-c"}, "mx-exit-a"},
	}
	for i, tc := range cases {
		if got := strategy.PickOutbound(tc.candidates); got != tc.want {
			t.Fatalf("roundRobin selection %d with candidates %v = %q; want %q",
				i, tc.candidates, got, tc.want)
		}
	}
}

func TestMultiExitBalancerUsesFallbackWhenCandidateSelectionFails(t *testing.T) {
	// A nil outbound manager makes SelectOutbounds fail before strategy
	// selection. Balancer.PickOutbound must route that failure to fallbackTag.
	balancer := &Balancer{fallbackTag: "mx-fallback"}
	got, err := balancer.PickOutbound()
	if err != nil {
		t.Fatalf("PickOutbound returned error %v; want fallback without error", err)
	}
	if got != "mx-fallback" {
		t.Fatalf("PickOutbound returned %q; want fallback tag mx-fallback", got)
	}
}


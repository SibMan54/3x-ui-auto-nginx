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

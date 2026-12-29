import plan from "../../docs/PLAN.md?raw";
import { Text } from "../ui";

export default function Plan() {
  return (
    <div className="page wide plan">
      <Text>{plan}</Text>
    </div>
  );
}
